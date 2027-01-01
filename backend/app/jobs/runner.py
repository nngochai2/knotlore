"""The Jobs API's async runner (spec §8): dispatches a job onto Phase 1's
`Pipeline.run` without an external queue — "run in-process via async task"
means literally that. `start()` fires the run as an `asyncio.Task` and
returns the `job_id` immediately; the run itself executes `Pipeline.run`
(a blocking, synchronous method) via `asyncio.to_thread` so it doesn't stall
the event loop for the whole job duration.

Progress and cancellation both go through the same two seams `Pipeline.run`
already exposes: the `progress` callback writes into `JobStore` on every
doc boundary, and `should_cancel` is a zero-arg callable backed by a
per-job `threading.Event` that `POST /jobs/{id}/cancel` sets. `JobStore`'s
own connection lock (see `app/jobs/store.py`) is what makes writing from this
worker thread safe.

Registries are injectable (default to the real `SOURCES`/`SINKS`), the same
seam `cli.run_ingest` uses, so tests can substitute fakes without a live
Neo4j.
"""

from __future__ import annotations

import asyncio
import functools
import sqlite3
import threading
import uuid
from dataclasses import replace
from typing import Any, Callable

from app.jobs.store import (
    CorrectionStore,
    HashStore,
    InstanceStore,
    JobErrorCode,
    JobStatusValue,
    JobStore,
    SourceKeyStore,
    now_iso,
)
from app.pipeline.core import Pipeline
from app.pipeline.registry import EXTRACTION_VERSION, SINKS, SOURCES
from app.pipeline.sinks.base import SinkAdapter
from app.pipeline.sources.base import EmptySourceError, SourceAdapter, SourceNotFoundError
from app.pipeline.types import ExtractionVersion
from app.runtime import DockerRuntime
from app.uploads.store import MissingFilesError, UploadStore


class JobRunner:
    def __init__(
        self,
        conn: sqlite3.Connection,
        sources: dict[str, tuple[type, Callable[[str], Any]]] = SOURCES,
        sinks: dict[str, Callable[[], SinkAdapter]] = SINKS,
        extraction_version: dict[str, Callable[[Any], ExtractionVersion | None]] = EXTRACTION_VERSION,
        docker: DockerRuntime | None = None,
        uploads: UploadStore | None = None,
    ) -> None:
        """`docker` is set when the backend runs in Docker, so a job whose
        folder is missing or empty can say what the container sees (#139)."""
        self.store = JobStore(conn)
        self.docker = docker
        self.uploads = uploads
        # How many of an upload source's changes a run has set out to read, so
        # a failed one isn't started again by itself (#212).
        self.attempted: dict[str, int] = {}
        # Same conn as `self.store`, exposed here so callers (the Jobs API,
        # tests) that already hold a `JobRunner` don't need a second wiring
        # path to reach the instance catalog (ADR-0025).
        self.instances = InstanceStore(conn)
        self.sources = sources
        self.sinks = sinks
        self.extraction_version = extraction_version
        # One HashStore shared across every job's run: it's a stateless
        # CRUD wrapper over `conn` (see `store.py`'s connection lock), so there's
        # nothing job-specific to isolate by holding a separate instance.
        self.hashes = HashStore(conn)
        self._corrections = CorrectionStore(conn)
        self._keys = SourceKeyStore(conn)
        self._cancel_events: dict[str, threading.Event] = {}
        # job_id -> instance_id, for the jobs pending or running here.
        self._live: dict[str, str] = {}
        # asyncio only holds a weak reference to a task once nothing else
        # references it — without this, a run started here could be
        # garbage-collected mid-flight. See the asyncio.create_task docs'
        # own warning about keeping a strong reference.
        self._tasks: dict[str, asyncio.Task[None]] = {}

    async def start(
        self,
        instance_id: str,
        source_type: str,
        source_path: str,
        sink_types: list[str],
        config_id: str,
        config_path: str | None = None,
        allow_empty_source: bool = False,
    ) -> str:
        """Create the job row and fire its run in the background. Returns
        immediately with the new `job_id` — callers observe progress via
        `JobStore`/`GET /jobs/{id}`, not by awaiting this call.

        `instance_id` (ADR-0025) is recorded on the job row and keys the run's
        hash rows, but isn't resolved here — the Jobs API looks it up via `InstanceStore` first
        and passes its `source_type`/`source_path`/`sink_types` through, so
        this method (and its tests) stay about run mechanics, not instance
        bookkeeping.

        `config_path` is the file the source's loader reads; it defaults to
        `config_id` itself. The Jobs API resolves a config id to its file
        through `ConfigsStore` and passes both, so the job row keeps the
        id the UI knows.

        `allow_empty_source` lets a run that finds no documents remove every
        one the Instance has recorded (#139); without it, such a run fails."""
        job_id = uuid.uuid4().hex
        self.store.create_job(
            job_id, instance_id, source_type, source_path, sink_types, config_id, now_iso()
        )

        cancel_event = threading.Event()
        self._cancel_events[job_id] = cancel_event
        self._live[job_id] = instance_id
        task = asyncio.create_task(
            self._run(
                job_id,
                instance_id,
                source_type,
                source_path,
                sink_types,
                config_path or config_id,
                cancel_event,
                allow_empty_source,
            )
        )
        self._tasks[job_id] = task
        task.add_done_callback(lambda _: self._tasks.pop(job_id, None))
        return job_id

    def is_busy(self, instance_id: str) -> bool:
        """Whether this process has a job pending or running for the Instance.
        A job row can say so with nothing running it, if the server stopped
        mid-job."""
        return instance_id in self._live.values()

    def cancel(self, job_id: str) -> bool:
        """Signal a running job to stop at its next doc boundary (spec §8).
        Returns False if `job_id` isn't currently running (unknown, or
        already terminal) — the caller decides what that means for the
        HTTP response."""
        event = self._cancel_events.get(job_id)
        if event is None:
            return False
        event.set()
        return True

    def _said(self, message: str) -> str:
        """A failure as it may be shown on any machine (#212)."""
        return message if self.uploads is None else self.uploads.hide_paths(message)

    async def _run(
        self,
        job_id: str,
        instance_id: str,
        source_type: str,
        source_path: str,
        sink_types: list[str],
        config_path: str,
        cancel_event: threading.Event,
        allow_empty_source: bool = False,
    ) -> None:
        try:
            self.store.mark_running(job_id, now_iso())
            adapter_cls, config_loader = self.sources[source_type]
            config = config_loader(config_path)
            source: SourceAdapter = adapter_cls(config)
            active_sinks = [self.sinks[name]() for name in sink_types]
            # `.get(..., lambda config: None)`, not `[source_type]`: an
            # unregistered source_type (test fakes, most obviously) simply
            # has no LLM fingerprint concept rather than failing the job —
            # unlike `self.sources`/`self.sinks` above, where an unknown key
            # legitimately should fail the job.
            extraction_version = self.extraction_version.get(source_type, lambda config: None)(
                config
            )

            def progress(doc_id: str, fraction: float) -> None:
                self.store.record_progress(job_id, fraction, now_iso())

            guard = None
            uploads = self.uploads
            if uploads is not None and uploads.is_upload_source(instance_id):
                guard = functools.partial(uploads.discover, instance_id)
                self.attempted[instance_id] = uploads.changes(instance_id)[0]
                # Only this app empties the folder, and the guard has refused
                # one with a file missing (#212).
                allow_empty_source = True

            result = await asyncio.to_thread(
                Pipeline().run,
                source=source,
                source_path=source_path,
                sinks=active_sinks,
                config=config,
                progress=progress,
                store=self.hashes,
                should_cancel=cancel_event.is_set,
                extraction_version=extraction_version,
                tombstones=self._corrections.tombstoned_edges,
                instance_id=instance_id,
                keys=self._keys,
                allow_empty_source=allow_empty_source,
                discover_guard=guard,
            )
            if guard is not None and uploads is not None:
                result.doc_statuses[:] = [
                    replace(
                        s,
                        error=None if s.error is None else uploads.hide_paths(s.error),
                        warning=None if s.warning is None else uploads.hide_paths(s.warning),
                    )
                    for s in result.doc_statuses
                ]
            status: JobStatusValue = "cancelled" if cancel_event.is_set() else "completed"
            self.store.complete_job(job_id, status, result, now_iso())
            if guard is not None and uploads is not None:
                # What a cancelled run set out to read counts as read, so it
                # isn't started again. What changed since gets its own run.
                uploads.mark_read(instance_id, self.attempted[instance_id])
        except MissingFilesError as exc:
            self.store.fail_job(job_id, self._said(str(exc)), now_iso(), error_code="files_missing")
        except (SourceNotFoundError, EmptySourceError) as exc:
            # A way on for the UI: Change folder, or confirm the folder is empty.
            code: JobErrorCode = "source_not_found" if isinstance(exc, SourceNotFoundError) else "empty_source"
            message = str(exc)
            if self.docker is not None and not (
                self.uploads is not None and self.uploads.is_upload_source(instance_id)
            ):
                hint = (
                    self.docker.missing_folder_hint()
                    if code == "source_not_found"
                    else self.docker.empty_folder_hint()
                )
                message = f"{message} {hint}"
            self.store.fail_job(job_id, self._said(message), now_iso(), error_code=code)
        except Exception as exc:
            # Anything raised outside Pipeline.run's own per-doc try/except
            # (unknown source_type/sink, an unreadable config file, ...) —
            # surfaced as the job's terminal error rather than crashing the
            # background task silently.
            self.store.fail_job(job_id, self._said(str(exc)), now_iso())
        finally:
            self._cancel_events.pop(job_id, None)
            self._live.pop(job_id, None)
