"""The pipeline core (spec §4.1): [SourceAdapter] -> [Extraction] ->
[RuleEngine] -> [SinkAdapter(s)].

Discover, then per doc load -> extract -> write to every sink, with
incremental re-ingestion layered on top when a `store` is supplied
(§6.1-§6.3): docs whose content and config are both unchanged are skipped
with zero graph writes,
every other doc gets `delete_non_curated_for_doc` before its fresh write (which
leaves out any edge a person has deleted or retyped, §6.4),
docs the running Instance previously saw but `discover()` no longer finds are
treated as removed the same way, and any orphan flags a sink's delete raises bubble
into `JobResult.orphans`. `store=None` keeps the original full-reingest
behavior — that's deliberate, not a fallback to patch over later: `preview`
must run through this exact method with a `DryRunSink` and no store, so a
preview run never perturbs the real hash table (see the design test below).

Design test (spec §4.1): the `preview` endpoint must be implementable as
`Pipeline.run` with a `DryRunSink` that collects instead of writes. If
preview ever needs a separate code path, this abstraction has failed and
must be fixed here, not worked around there.
"""

from __future__ import annotations

import os

from dataclasses import replace
from datetime import UTC, datetime
from typing import Any, Callable

from app.jobs.store import HashStore, SourceKeyStore
from app.pipeline.fingerprint import config_fingerprint
from app.pipeline.sinks.base import SinkAdapter
from app.pipeline.source_keys import source_key_for
from app.pipeline.sources.base import (
    EmptySourceError,
    KeyedSource,
    SourceAdapter,
    UnreadableDocumentError,
    WarningSource,
)
from app.pipeline.types import DocStatus, ExtractionResult, ExtractionVersion, JobResult, SourceDoc

# Reports (doc_id, progress fraction 0.0-1.0) as a job proceeds.
ProgressCallback = Callable[[str, float], None]

# The (from_id, type, to_id) of every edge a person has removed (ADR-0010).
Tombstones = Callable[[], set[tuple[str, str, str]]]


# Runs a source's listing, and may refuse or narrow it.
DiscoverGuard = Callable[[Callable[[], list[SourceDoc]]], list[SourceDoc]]


def _without_tombstoned(
    result: ExtractionResult, tombstoned: set[tuple[str, str, str]]
) -> ExtractionResult:
    return replace(
        result,
        relationships=tuple(
            r for r in result.relationships if (r.from_id, r.type, r.to_id) not in tombstoned
        ),
    )


def _for_the_list(exc: Exception, doc: SourceDoc) -> str:
    """What a source's page says about a failure. It is read from other
    machines, so it names the document as the list does, not by its path on
    this one (#211)."""
    if isinstance(exc, OSError) and exc.strerror:
        return f"The file couldn't be read: {exc.strerror}."
    message = str(exc)
    # Only a whole path: a source may give a short name that is part of words.
    return message.replace(doc.path, doc.label or "the file") if os.path.isabs(doc.path) else message


class Pipeline:
    def run(
        self,
        source: SourceAdapter,
        source_path: str,
        sinks: list[SinkAdapter],
        config: Any,
        progress: ProgressCallback,
        store: HashStore | None = None,
        should_cancel: Callable[[], bool] | None = None,
        extraction_version: ExtractionVersion | None = None,
        tombstones: Tombstones | None = None,
        instance_id: str | None = None,
        keys: SourceKeyStore | None = None,
        allow_empty_source: bool = False,
        discover_guard: DiscoverGuard | None = None,
    ) -> JobResult:
        """`instance_id` names the Instance whose hash rows this run reads and
        writes, and is required with a `store`: only that Instance's own
        documents are skipped or treated as removed (ADR-0025).

        `keys` gives a folder source the Instance's source key, which is part
        of its ids (ADR-0044). Without it, or without an `instance_id`, ids
        are unkeyed, as `preview`'s are.

        `should_cancel` (spec §8) is polled at each doc boundary, not
        mid-doc: a cancelled run stops picking up new docs but never
        interrupts one already being written, so completed docs are never
        rolled back and the doc in flight either finishes clean or (if
        cancellation lands between docs) never starts.

        A document is also read again when `config`, apart from its `name` and
        the source's `unfingerprinted_settings`, or the source's
        `parser_version` differs from what it was last read with (ADR-0020,
        #172).

        `extraction_version` (ADR-0020) is this run's LLM prompt/model
        fingerprint, or `None` for sources/configs with no such concept.
        Compared alongside `content_hash` in the skip check below: an
        unchanged document whose fingerprint has also drifted since the
        last run is *not* skipped, so a `prompt_version` bump or a model
        swap forces the same delete-then-rewrite path a content change
        already gets — Pipeline.run stays oblivious to what the fingerprint
        actually encodes, it only ever compares it for equality.

        A non-`None` `extraction.warning` (ADR-0022) — a degraded, partial
        extraction rather than a hard failure — surfaces on the doc's
        `DocStatus` as usual (`outcome` stays `"updated"`, regex/other
        output still wrote), but is written to `store` as if this run had
        no `extraction_version` at all: the next run's fingerprint
        comparison then finds a mismatch regardless of whether the
        document's content or the configured model/prompt_version changes
        again, forcing a retry instead of silently treating the degraded
        run as "successfully extracted at the current version" forever.

        A run that discovers no documents where the Instance has some recorded
        raises `EmptySourceError` and removes nothing, unless
        `allow_empty_source` says the source really is empty now (ADR-0008,
        #139): an empty folder can be a Docker mount whose host folder is gone.
        """
        if store is not None and instance_id is None:
            raise ValueError("a run with a store needs the instance_id its hash rows belong to")
        if keys is not None and instance_id is not None and isinstance(source, KeyedSource):
            source.source_key = source_key_for(keys, instance_id, source, source_path, sinks)
        fingerprint = config_fingerprint(
            config,
            getattr(source, "parser_version", 0),
            getattr(source, "unfingerprinted_settings", ()),
        )
        # An upload source's listing is checked against its records (#212).
        docs = (
            source.discover(source_path)
            if discover_guard is None
            else discover_guard(lambda: source.discover(source_path))
        )
        relinks = getattr(source, "links_resolve_against_other_documents", False)
        # Skipped documents, with the position of their status in the result.
        unchanged: list[tuple[SourceDoc, int]] = []
        cancelled = False
        # What the Instance's hash rows said before this run.
        previously_seen: set[str] = set()
        awaiting: set[str] = set()
        result = JobResult()
        if isinstance(source, WarningSource):
            result.warnings.extend(source.run_warnings())
        total = len(docs)

        if store is not None and instance_id is not None:
            discovered_ids = {doc.doc_id for doc in docs}
            previously_seen = store.doc_ids_for_instance(instance_id)
            if not docs and previously_seen and not allow_empty_source:
                raise EmptySourceError(
                    f"Found no documents in '{source_path}', but this source has "
                    f"{len(previously_seen)} recorded. Nothing was removed. If the source is "
                    "really empty now, run it again and confirm that they should be removed."
                )
            awaiting = store.doc_ids_awaiting_links(instance_id)

        # Before anything is removed or written: a graph sink upgrades an
        # earlier version's graph, and a failure ends the run (ADR-0050).
        for sink in sinks:
            prepare = getattr(sink, "prepare", None)
            if prepare is not None:
                prepare()

        if store is not None and instance_id is not None:
            for doc_id in sorted(previously_seen - discovered_ids):
                if should_cancel is not None and should_cancel():
                    return result
                self._remove_doc(doc_id, sinks, store, instance_id, result)
            # Discovery succeeded and every removal is done. One that never
            # read has nothing to remove, only its state. Not on finding none
            # at all: where nothing is recorded that run still succeeds, and an
            # unmounted folder mustn't empty the list (#211).
            if docs or allow_empty_source:
                store.keep_states(instance_id, discovered_ids)

        for i, doc in enumerate(docs):
            if should_cancel is not None and should_cancel():
                cancelled = True
                break
            label = doc.label or None
            try:
                if (
                    store is not None
                    and instance_id is not None
                    and store.get_hash(instance_id, doc.doc_id) == doc.content_hash
                    and store.get_extraction_version(instance_id, doc.doc_id) == extraction_version
                    and store.get_config_fingerprint(instance_id, doc.doc_id) == fingerprint
                ):
                    unchanged.append((doc, len(result.doc_statuses)))
                    result.doc_statuses.append(DocStatus(doc.doc_id, "skipped", label=label))
                    store.record_unchanged(instance_id, doc.doc_id, label)
                    progress(doc.doc_id, (i + 1) / total)
                    continue

                loaded = source.load(doc)
                extraction = source.extract(loaded, config)

                if store is not None and instance_id is not None:
                    # Until the new row is recorded, the graph may hold only
                    # part of this document: retry it even if the config is
                    # changed back (#172).
                    store.forget_config_fingerprint(instance_id, doc.doc_id)
                    # Clear what this document contributed before rewriting
                    # it (§6.1). With no hash row the graph may still hold it
                    # (an upgraded database), so that counts too. The nodes
                    # about to be written again stay, or deleting them would
                    # take other documents' edges into them along.
                    keep = [e.id for e in extraction.entities]
                    for sink in sinks:
                        report = sink.delete_non_curated_for_doc(doc.doc_id, keep=keep)
                        result.orphans.extend(report.orphans)

                if tombstones is not None:
                    # Read per document, so a deletion made while the job
                    # runs is honoured by the documents still to be written.
                    extraction = _without_tombstoned(extraction, tombstones())

                resolved: set[str] = set()
                for sink in sinks:
                    resolved.update(sink.write(doc.doc_id, extraction).resolved_orphans)
                if resolved:
                    # The cleanup flagged these before the rewrite; the
                    # rewrite restored what they rest on (§6.3).
                    result.orphans[:] = [o for o in result.orphans if o.edge_id not in resolved]

                warnings = (extraction.document_warning, extraction.warning)
                warning = " ".join(filter(None, warnings)) or None
                if store is not None and instance_id is not None:
                    version_to_record = (
                        extraction_version if extraction.warning is None else None
                    )
                    store.set_hash(
                        instance_id,
                        doc.doc_id,
                        loaded.doc.content_hash,
                        datetime.now(UTC).isoformat(),
                        prompt_version=(
                            version_to_record.prompt_version
                            if version_to_record is not None
                            else None
                        ),
                        model=version_to_record.model if version_to_record is not None else None,
                        label=label,
                        config_fingerprint=fingerprint,
                        warning=warning,
                        unread=extraction.unread,
                        # New to this Instance, or still waiting from an
                        # earlier run.
                        awaiting_links=relinks
                        and (doc.doc_id not in previously_seen or doc.doc_id in awaiting),
                    )

                result.doc_statuses.append(
                    DocStatus(doc.doc_id, "updated", warning=warning, label=label, unread=extraction.unread)
                )
            except Exception as exc:
                # The run's details keep what was actually raised.
                technical = str(exc.__cause__) if isinstance(exc, UnreadableDocumentError) else str(exc)
                result.doc_statuses.append(DocStatus(doc.doc_id, "failed", technical, label=label))
                if store is not None and instance_id is not None:
                    store.record_failure(instance_id, doc.doc_id, label, _for_the_list(exc, doc))
            progress(doc.doc_id, (i + 1) / total)

        if relinks and store is not None and instance_id is not None and not cancelled:
            self._add_links_into_new_docs(
                source, sinks, config, store, instance_id, unchanged, tombstones, should_cancel, result
            )

        return result

    def _add_links_into_new_docs(
        self,
        source: SourceAdapter,
        sinks: list[SinkAdapter],
        config: Any,
        store: HashStore,
        instance_id: str,
        unchanged: list[tuple[SourceDoc, int]],
        tombstones: Tombstones | None,
        should_cancel: Callable[[], bool] | None,
        result: JobResult,
    ) -> None:
        """Writes the links that unchanged documents have into documents still
        awaiting them (#109), after this run's own writes. Documents rewritten
        in this run resolved their links against everything already. The
        targets stay waiting, for the next run, unless every document is done."""
        # A new document that failed this run has no node to link to yet.
        failed = {s.doc_id for s in result.doc_statuses if s.outcome == "failed"}
        targets = store.doc_ids_awaiting_links(instance_id) - failed
        if not targets:
            if not store.doc_ids_awaiting_links(instance_id):
                store.clear_link_warnings(instance_id)
            return
        complete = True
        for doc, position in unchanged:
            if should_cancel is not None and should_cancel():
                return
            try:
                extraction = source.extract(source.load(doc), config)
                links = replace(
                    extraction,
                    entities=(),
                    relationships=tuple(r for r in extraction.relationships if r.to_id in targets),
                )
                if tombstones is not None:
                    links = _without_tombstoned(links, tombstones())
                if links.relationships:
                    for sink in sinks:
                        sink.write(doc.doc_id, links)
            except Exception as exc:
                complete = False
                missing = f"Links to newly added documents are missing, the next run retries: {exc}"
                result.doc_statuses[position] = replace(result.doc_statuses[position], warning=missing)
                store.record_unchanged(instance_id, doc.doc_id, doc.label or None, missing)
        if complete:
            store.mark_linked(instance_id, targets)
            store.clear_link_warnings(instance_id)

    def _remove_doc(
        self,
        doc_id: str,
        sinks: list[SinkAdapter],
        store: HashStore,
        instance_id: str,
        result: JobResult,
    ) -> None:
        """A doc SQLite previously tracked that `discover()` no longer finds
        (deleted from the vault/folder between runs) gets the same
        non-curated cleanup as a changed doc (ADR-0008), then its hash row
        is dropped so a later doc reusing the same id starts fresh. Its
        label is read from that row: discovery can't supply it any more."""
        label = store.get_label(instance_id, doc_id)
        for sink in sinks:
            report = sink.delete_non_curated_for_doc(doc_id)
            result.orphans.extend(report.orphans)
        store.delete_hash(instance_id, doc_id)
        result.doc_statuses.append(DocStatus(doc_id, "removed", label=label))
