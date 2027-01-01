"""When uploaded files are read (#212): straight away, by a run with the rules
of the source's last one.

A run starts once no upload has been arriving for a moment, so files sent
together share it, and in any case once a change has waited long enough. While
a run is going, changes wait for one more after it. A failed run isn't started
again until the next change, or the next start of the server."""

from __future__ import annotations

import asyncio
import logging
import time
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from app.configs.store import ConfigsStore, InvalidConfigIdError
from app.jobs.runner import JobRunner
from app.jobs.store import InstanceRow, now_iso
from app.pipeline.fingerprint import config_fingerprint
from app.uploads.store import UploadStore

logger = logging.getLogger(__name__)

# Whether a source has rules to read uploads with.
Rules = Literal["none", "missing", "ok"]


@dataclass(frozen=True)
class Timing:
    # How long after the last upload a run starts, in seconds.
    quiet: float = 2.0
    # The longest a change waits for uploads still arriving.
    max_wait: float = 60.0
    # The longest an upload may send nothing before it is dropped.
    idle: float = 60.0
    # The longest an upload may take in all, so slow ones don't hold every place.
    longest: float = 600.0
    poll: float = 0.25
    purge_every: float = 3600.0


class UploadService:
    def __init__(
        self, store: UploadStore, runner: JobRunner, configs: ConfigsStore, timing: Timing = Timing()
    ) -> None:
        self.store = store
        self.runner = runner
        self.configs = configs
        self.timing = timing
        # Uploads arriving now: how many per source, and their bytes in all.
        self.arriving: Counter[str] = Counter()
        self.arriving_bytes = 0
        self._last_arrival: dict[str, float] = {}
        self._following: dict[str, asyncio.Task[None]] = {}
        self._purging: asyncio.Task[None] | None = None

    def arrived(self, instance_id: str) -> None:
        self._last_arrival[instance_id] = time.monotonic()

    def rules(self, instance: InstanceRow) -> tuple[Rules, Path | None]:
        if instance.last_config_id is None:
            return "none", None
        try:
            path = self.configs.path_for(instance.last_config_id)
        except InvalidConfigIdError:
            path = None
        return ("missing", None) if path is None else ("ok", path)

    def rules_changed(self, instance: InstanceRow) -> bool:
        """Whether a run now would read documents again: one was read with other
        rules, or by another way of reading Word files (#172)."""
        _, path = self.rules(instance)
        if path is None:
            return False
        adapter_cls, load = self.runner.sources[instance.source_type]
        try:
            config = load(str(path))
        except Exception:
            # The run will say what is wrong with it.
            return False
        current = config_fingerprint(
            config,
            getattr(adapter_cls, "parser_version", 0),
            getattr(adapter_cls, "unfingerprinted_settings", ()),
        )
        return bool(self.runner.hashes.config_fingerprints(instance.id) - {current})

    def unread(self, instance_id: str) -> bool:
        changes, read = self.store.changes(instance_id)
        return changes > read

    def due(self, instance_id: str) -> bool:
        """Whether a run will start by itself for the source's changes."""
        changes, read = self.store.changes(instance_id)
        return changes > max(read, self.runner.attempted.get(instance_id, 0))

    def schedule(self, instance_id: str) -> None:
        """Sees to it that the source's changes get read."""
        task = self._following.get(instance_id)
        if task is None or task.done():
            self._following[instance_id] = asyncio.create_task(self._follow(instance_id))

    async def _follow(self, instance_id: str) -> None:
        # Since the oldest change still waiting for a run.
        since = time.monotonic()
        while self.due(instance_id):
            quiet = (
                not self.arriving[instance_id]
                and time.monotonic() - self._last_arrival.get(instance_id, 0.0) >= self.timing.quiet
            )
            overdue = time.monotonic() - since >= self.timing.max_wait
            if (quiet or overdue) and not self.runner.is_busy(instance_id):
                if not await self._start(instance_id):
                    return
                since = time.monotonic()
            await asyncio.sleep(self.timing.poll)

    async def _start(self, instance_id: str) -> bool:
        instance = self.runner.instances.get_instance(instance_id)
        if instance is None:
            return False
        _, path = self.rules(instance)
        if path is None or instance.last_config_id is None:
            return False
        # Here too, so a run that fails before listing isn't started again.
        self.runner.attempted[instance_id] = self.store.changes(instance_id)[0]
        await self.runner.start(
            instance_id=instance.id,
            source_type=instance.source_type,
            source_path=instance.source_path,
            sink_types=instance.sinks,
            config_id=instance.last_config_id,
            config_path=str(path),
        )
        return True

    async def start(self) -> None:
        """For a server that is starting."""
        try:
            await asyncio.to_thread(self.store.recover)
            # One the server stopped in the middle of removing.
            for instance_id in self.store.deleted_ids():
                if self.runner.instances.exists(instance_id):
                    self.runner.instances.delete_instance(instance_id)
            await self.remove_unrun()
            await asyncio.to_thread(self.store.purge)
        except Exception:
            logger.exception("couldn't tidy the uploaded files")
        for instance_id in self.store.source_ids():
            self._follow_the_data_folder(instance_id)
            if self.unread(instance_id):
                self.schedule(instance_id)
        self._purging = asyncio.create_task(self._purge_now_and_then())

    def _follow_the_data_folder(self, instance_id: str) -> None:
        """A data folder that was moved takes its sources' paths with it."""
        instance = self.runner.instances.get_instance(instance_id)
        folder = self.store.folder(instance_id)
        if instance is not None and instance.source_path != str(folder) and folder.is_dir():
            self.runner.instances.update_instance(instance_id, now_iso(), source_path=str(folder))

    async def _purge_now_and_then(self) -> None:
        while True:
            await asyncio.sleep(self.timing.purge_every)
            try:
                await self.remove_unrun()
                await asyncio.to_thread(self.store.purge)
            except Exception:
                logger.exception("couldn't delete expired uploaded files")

    async def remove_unrun(self) -> None:
        """Removes the sources Add source made and nobody ran or touched for
        long enough (#213), setting their files aside like any deleted ones.

        On the event loop, and with no `await` between looking again and
        removing: a request that starts a run, or begins an upload, is then
        either before the look or after the source is gone."""
        for instance_id in self.store.left_unrun():
            with self.store.unless_changing() as held:
                # Files moving now: look again another time.
                if not held or self.arriving[instance_id] or self.runner.is_busy(instance_id):
                    continue
                instance = self.runner.instances.get_instance(instance_id)
                if instance is None or instance_id not in self.store.left_unrun():
                    continue
                try:
                    self.store.delete_source(instance_id, instance.name, address="server", why="unrun")
                except OSError:
                    logger.exception("couldn't remove an unrun source")
                    continue
                self.runner.instances.delete_instance(instance_id)
                logger.info("removed the unrun source %r, keeping its files", instance.name)

    def stop(self) -> None:
        for task in [*self._following.values(), *([self._purging] if self._purging else [])]:
            task.cancel()
