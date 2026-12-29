"""Moving one of two Instances that share documents to ids of its own, in
place (`cli.py split-ids`, ADR-0044)."""

from __future__ import annotations

from dataclasses import dataclass

from app.db.neo4j_client import graph_address
from app.jobs.store import RecordedDocument, SourceKeyStore, SplitPlan
from app.pipeline.sinks.neo4j import Neo4jSink, OwnedNode
from app.pipeline.source_keys import free_source_key
from app.pipeline.sources.ids import (
    SOURCES_FROM_BEFORE_KEYS,
    canonical_path,
    document_id,
    entry_id,
)


class SplitError(Exception):
    """Why a split can't go ahead. Nothing has been changed."""


# The sources where every document writes at least one node.
_ALWAYS_WRITES_A_NODE = frozenset({"obsidian"})

# One folder, as the Instances that ingest it see it: (source type, canonical path).
_Folder = tuple[str, str]


def _folder(document: RecordedDocument) -> _Folder:
    return document.source_type, canonical_path(document.source_path)


@dataclass(frozen=True)
class Collision:
    """An Instance with documents that a different folder also records."""

    instance_id: str
    name: str
    source_path: str
    shared: int


@dataclass(frozen=True)
class Preview:
    plan: SplitPlan
    # The names of the Instances sharing with the one that moves.
    keeping: list[str]
    # "A -TYPE-> B" for each curated edge that stays on a shared node.
    curated_on_shared: list[str]
    # Documents of the moving folder that have no node, as a Word file with no
    # requirements has none.
    without_nodes: int


def _wrong_graph() -> SplitError:
    return SplitError(
        f"The graph at {graph_address()} doesn't hold this folder's documents, so nothing was "
        "changed. Check NEO4J_URI: it must name the graph this database's runs wrote to."
    )


def _folder_documents(keys: SourceKeyStore) -> list[RecordedDocument]:
    return [d for d in keys.recorded_documents() if d.source_type in SOURCES_FROM_BEFORE_KEYS]


def _folders_by_document(documents: list[RecordedDocument]) -> dict[str, set[_Folder]]:
    folders: dict[str, set[_Folder]] = {}
    for document in documents:
        folders.setdefault(document.doc_id, set()).add(_folder(document))
    return folders


def _check_records(keys: SourceKeyStore) -> None:
    """Which documents are shared is read from the records, so they must be
    whole."""
    incomplete = keys.incomplete_instances(SOURCES_FROM_BEFORE_KEYS)
    if incomplete:
        listed = "".join(f"\n  {name}: {why}" for name, why in incomplete)
        raise SplitError(
            "Without every document recorded, a shared one can look unshared. Run each of these "
            "to completion from the app first (a `cli.py` run records no job), or delete any whose "
            f"content no longer matters:{listed}"
        )


def collisions(keys: SourceKeyStore) -> list[Collision]:
    _check_records(keys)
    documents = _folder_documents(keys)
    folders = _folders_by_document(documents)
    found: dict[str, Collision] = {}
    for d in documents:
        if len(folders[d.doc_id]) > 1:
            previous = found.get(d.instance_id)
            count = previous.shared + 1 if previous else 1
            found[d.instance_id] = Collision(d.instance_id, d.name, d.source_path, count)
    return sorted(found.values(), key=lambda c: (c.source_path, c.instance_id))


def _renamed(node: OwnedNode, old_doc: str, new_doc: str) -> str | None:
    """The id the node would have under `new_doc`, or None if its id isn't one
    of the known forms."""
    if node.id == old_doc:
        return new_doc
    for name in (node.req_id, node.name):
        if name is not None and entry_id(node.label, old_doc, name) == node.id:
            return entry_id(node.label, new_doc, name)
    return None


def preview_split(
    keys: SourceKeyStore, graph: Neo4jSink, instance_id: str, *, own_without_nodes: bool = False
) -> Preview:
    """What moving the Instance would do. Reads only. Instances of the same
    folder move with it, since they share a key. `own_without_nodes` says that
    the folder's own documents are expected to have none."""
    _check_records(keys)
    documents = _folder_documents(keys)
    folders = _folders_by_document(documents)
    mine = next((d for d in documents if d.instance_id == instance_id), None)
    moving = [d for d in documents if mine is not None and _folder(d) == _folder(mine)]
    shared = {d.doc_id for d in moving if len(folders[d.doc_id]) > 1}
    if mine is None or not shared:
        raise SplitError(f"Instance {instance_id!r} shares no document with another folder: nothing to split")

    unlabelled = sorted({d.name for d in moving if d.label is None})
    if unlabelled:
        raise SplitError(f"Run {', '.join(unlabelled)} once first: some of its documents have no recorded path")

    folder = _folder(mine)
    key = free_source_key(keys, mine.source_type, mine.source_path)

    labels = {d.doc_id: d.label for d in moving if d.label is not None}
    for old, label in labels.items():
        if document_id("", label) != old:
            raise SplitError(f"{label!r} isn't recorded under its unkeyed id, so this folder can't be split")
    new_docs = {old: document_id(key, label) for old, label in labels.items()}

    renamed_docs = {old: new for old, new in new_docs.items() if old not in shared}
    copied = {old: new for old, new in new_docs.items() if old in shared}
    renamed_nodes: dict[str, str] = {}
    shared_nodes: list[str] = []
    nodes = graph.nodes_owned_by(list(new_docs))
    present = {node.source_doc for node in nodes}
    # Its own documents, where it has any: shared ones are also the other
    # folder's, so finding those proves less. A Word file with no requirements
    # writes no node, but only the person can say that's why there is none.
    if not present.intersection(renamed_docs or copied):
        if not present or mine.source_type in _ALWAYS_WRITES_A_NODE:
            raise _wrong_graph()
        if not own_without_nodes:
            raise SplitError(
                f"The graph at {graph_address()} has no node for any document only this folder "
                "has. If they are Word files with no requirements, add --own-without-nodes; "
                "otherwise check NEO4J_URI."
            )
    for node in nodes:
        new_id = _renamed(node, node.source_doc, new_docs[node.source_doc])
        if node.source_doc in shared:
            shared_nodes.append(node.id)
            if new_id is not None:
                copied[node.id] = new_id
        elif new_id is None:
            raise SplitError(f"Node {node.id!r} ({node.name}) has an id of no known form, so it can't be renamed")
        else:
            renamed_nodes[node.id] = new_id

    moving_ids = sorted({d.instance_id for d in moving})
    others = {d.instance_id: d.name for d in documents if d.doc_id in shared and _folder(d) != folder}
    plan = SplitPlan(
        instance_ids=moving_ids,
        reingest=sorted({*moving_ids, *others}),
        source_type=mine.source_type,
        source_path=mine.source_path,
        source_key=key,
        renamed_docs=renamed_docs,
        renamed_nodes=renamed_nodes,
        copied=copied,
        shared_docs={old: new_docs[old] for old in shared},
        documents_in_graph=sorted(present),
    )
    return Preview(
        plan, sorted(others.values()), graph.curated_edges_at(shared_nodes), len(new_docs) - len(present)
    )


def apply_split(keys: SourceKeyStore, graph: Neo4jSink, plan: SplitPlan) -> None:
    """Saves the plan, renames in the graph, then changes the records in one
    transaction. Every step can be repeated, so a stopped split is finished by
    calling this again with the saved plan. Changes nothing against a graph
    that doesn't hold the plan's documents: the records would be rewritten for
    nodes that were never renamed."""
    renames = {**plan.renamed_docs, **plan.shared_docs}
    held = {node.source_doc for node in graph.nodes_owned_by([*renames, *renames.values()])}
    if any(old not in held and renames[old] not in held for old in plan.documents_in_graph):
        raise _wrong_graph()
    keys.save_split(plan)
    graph.rename_ids(plan.renamed_nodes, plan.renamed_docs)
    keys.finish_split(plan)
