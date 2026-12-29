"""Which source key an Instance's ids include, decided at its first run
(ADR-0044)."""

from __future__ import annotations

from collections.abc import Sequence

from app.jobs.store import SourceKeyStore, now_iso
from app.pipeline.sinks.base import GRAPH_SINKS, SinkAdapter
from app.pipeline.sources.base import KeyedSource
from app.pipeline.sources.ids import canonical_path, default_source_key, document_id


class SplitPendingError(Exception):
    """An unfinished `split-ids` has this Instance's graph half renamed."""


class GraphLookupError(Exception):
    """The graph couldn't be read, so no key was decided."""


def source_key_for(
    keys: SourceKeyStore,
    instance_id: str,
    source: KeyedSource,
    source_path: str,
    sinks: Sequence[SinkAdapter],
) -> str:
    """The Instance's key, deciding and storing it first if it has none. Call
    before anything is written."""
    writes_graph = any(sink.sink_type in GRAPH_SINKS for sink in sinks)
    split = keys.pending_split()
    # By folder too: deleting and recreating the Instance mustn't get round it.
    if split is not None and writes_graph and (
        instance_id in split.reingest
        or (split.source_type, canonical_path(split.source_path))
        == (source.source_type, canonical_path(source_path))
    ):
        raise SplitPendingError(
            "A split of this source's ids is unfinished. Run `cli.py split-ids --apply` to finish it."
        )
    # One decision at a time, so two can't adopt the same content.
    with keys.deciding:
        key = keys.key(instance_id)
        if key is None:
            key = _decide(keys, instance_id, source, source_path, sinks)
            # A dry run keeps its key to itself: nobody looked at the graph.
            keys.assign(instance_id, source.source_type, source_path, key, remember=writes_graph)
    return key


def _decide(
    keys: SourceKeyStore,
    instance_id: str,
    source: KeyedSource,
    source_path: str,
    sinks: Sequence[SinkAdapter],
) -> str:
    # It ran before it had a key, so it ran without one.
    if keys.has_hashes(instance_id):
        return ""
    source_type = source.source_type
    remembered = keys.remembered(source_type, source_path)
    if remembered is not None:
        return remembered

    source.source_key = ""
    documents = source.discover(source_path)
    # What each id is made of, apart from the key.
    names = {d.id_name or d.label: d for d in documents}
    canonical = canonical_path(source_path)
    default = default_source_key(canonical)
    # The id each document would have under `key` -> the hashes the graph may
    # hold for it.
    def ids_under(key: str) -> dict[str, set[str]]:
        return {document_id(key, n): {d.content_hash, d.former_hash} - {""} for n, d in names.items()}

    def in_graph(doc_ids: dict[str, set[str]]) -> dict[str, set[str]]:
        found: dict[str, set[str]] = {}
        for sink in sinks:
            lookup = getattr(sink, "content_hashes_by_doc", None)
            if lookup is not None:
                try:
                    owned = lookup(list(doc_ids))
                except Exception as exc:
                    raise GraphLookupError(
                        "Couldn't read the graph to decide this source's key, "
                        f"so nothing was ingested: {exc}"
                    ) from exc
                for doc_id, hashes in owned.items():
                    found.setdefault(doc_id, set()).update(hashes)
        return found

    free = not keys.used_for_another_path(default, source_type, source_path)
    # The graph already holds this folder under its default key, as after a
    # lost database.
    if free and in_graph(ids_under(default)):
        return default

    # Content an earlier version left, which no Instance's records claim: take
    # it over if more than half of it is what the folder holds now.
    unkeyed = ids_under("")
    found = in_graph(unkeyed)
    unclaimed = set(found) - keys.claimed(found)
    matching = [doc_id for doc_id in unclaimed if unkeyed[doc_id] & found[doc_id]]
    if len(matching) * 2 > len(unclaimed):
        labels = {document_id("", n): d.label for n, d in names.items()}
        # Before the key is stored: should this stop here, rows without a key
        # still mean the empty one.
        keys.claim(instance_id, {doc_id: labels[doc_id] for doc_id in unclaimed}, now_iso())
        return ""

    return free_source_key(keys, source_type, source_path)


def free_source_key(keys: SourceKeyStore, source_type: str, source_path: str) -> str:
    """The folder's default key, or the next one no other folder uses."""
    canonical = canonical_path(source_path)
    key, n = default_source_key(canonical), 1
    while keys.used_for_another_path(key, source_type, source_path):
        n += 1
        key = default_source_key(canonical, n)
    return key
