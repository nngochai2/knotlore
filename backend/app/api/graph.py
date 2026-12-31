"""The Graph API (#12; spec §8): what the graph canvas reads, and the human
corrections it writes.

    GET    /graph/subgraph            ?center_id&depth&types -> {nodes, relationships, truncated}
    GET    /graph/overview            ?limit= -> {nodes, relationships, truncated, total_nodes}
    GET    /graph/search              ?q=&limit= -> {nodes}
    GET    /graph/documents           ?doc_id=&doc_id= -> {documents}
    GET    /graph/document            ?doc_id= -> {nodes, relationships, truncated}
    POST   /graph/relationships       {from_id, to_id, type} -> {relationship, created}
    PUT    /graph/relationships/{id}  {type} -> relationship
    DELETE /graph/relationships/{id}

Every correction is logged before the graph is written (spec §6.4). The log
doubles as the tombstone list ingestion consults, so a deleted or retyped
edge isn't recreated from its source (ADR-0010). No endpoint creates or
edits nodes.

Handlers are plain `def`: the Neo4j driver blocks, so FastAPI runs them in
its thread pool.
"""

from __future__ import annotations

import importlib
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import asdict
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from app.api._models import ResponseModel
from app.db.graph_store import DocumentNodes, GraphRelationship, GraphStore, GraphUnavailableError
from app.jobs.store import CorrectionStore, HashStore, now_iso

_kg_schema = importlib.import_module("kg-schema")

NODE_CAP = 300
# The overview's default and largest size (#142); KNOTLORE_GRAPH_OVERVIEW_NODES.
OVERVIEW_CAP = 500
MAX_DEPTH = 5
# The most documents asked about at once: a page of a source's list.
DOCUMENT_PAGE_CAP = 100

# The type is checked in the handler; the enum here types the generated client.
_REL_TYPE_FIELD = Field(json_schema_extra={"enum": list(_kg_schema.RELATIONSHIP_TYPES)})


class GraphNodeOut(ResponseModel):
    id: str
    type: str | None
    name: str
    origin: str | None
    rule_id: str | None
    source_doc: str | None
    properties: dict[str, Any]


class GraphRelationshipOut(ResponseModel):
    id: str
    from_id: str
    to_id: str
    type: str
    origin: str
    rule_id: str | None
    source_doc: str | None
    # What the source document is called (#119). Null without one, or when no
    # label was recorded for it.
    source_label: str | None
    properties: dict[str, Any]


class SubgraphOut(ResponseModel):
    nodes: list[GraphNodeOut]
    relationships: list[GraphRelationshipOut]
    truncated: bool


class OverviewOut(SubgraphOut):
    # The whole graph's node count: more than len(nodes) when truncated.
    total_nodes: int


class SearchOut(ResponseModel):
    nodes: list[GraphNodeOut]


class DocumentNodesOut(ResponseModel):
    doc_id: str
    requirements: int
    nodes: int
    type: str | None


class DocumentNodesListOut(ResponseModel):
    documents: list[DocumentNodesOut]


class RelationshipWriteOut(ResponseModel):
    relationship: GraphRelationshipOut
    # False when an existing edge of this type was made curated instead.
    created: bool


class CreateRelationshipRequest(BaseModel):
    from_id: str
    to_id: str
    type: str = _REL_TYPE_FIELD


class RetypeRelationshipRequest(BaseModel):
    type: str = _REL_TYPE_FIELD


@contextmanager
def _graph_errors() -> Iterator[None]:
    try:
        yield
    except GraphUnavailableError as exc:
        raise HTTPException(503, str(exc)) from exc


def _check_type(rel_type: str) -> None:
    if rel_type not in _kg_schema.RELATIONSHIP_TYPES:
        raise HTTPException(422, f"Unknown relationship type: {rel_type!r}")


def create_graph_router(
    store: GraphStore,
    corrections: CorrectionStore,
    hashes: HashStore,
    node_cap: int = NODE_CAP,
    overview_cap: int = OVERVIEW_CAP,
) -> APIRouter:
    router = APIRouter(prefix="/graph", tags=["graph"])

    def relationships_out(relationships: Sequence[GraphRelationship]) -> list[GraphRelationshipOut]:
        labels = hashes.labels({r.source_doc for r in relationships if r.source_doc is not None})
        return [
            GraphRelationshipOut(**asdict(r), source_label=labels.get(r.source_doc or ""))
            for r in relationships
        ]

    def relationship_out(relationship: GraphRelationship) -> GraphRelationshipOut:
        return relationships_out([relationship])[0]

    def log(action: str, edge_type: str, from_id: str, to_id: str, rule_id: str | None) -> None:
        corrections.log(action, edge_type, from_id, to_id, rule_id, now_iso())

    def existing(relationship_id: str) -> GraphRelationship:
        edge = store.relationship(relationship_id)
        if edge is None:
            raise HTTPException(404, "Relationship not found")
        return edge

    @router.get("/subgraph", response_model=SubgraphOut)
    def subgraph(
        center_id: str,
        depth: Annotated[int, Query(ge=1, le=MAX_DEPTH)] = 1,
        types: Annotated[list[str] | None, Query(description="Entity types of the neighbours")] = None,
    ) -> SubgraphOut:
        unknown = sorted(set(types or ()) - set(_kg_schema.ENTITY_TYPES))
        if unknown:
            raise HTTPException(422, f"Unknown entity types: {unknown}")
        with _graph_errors():
            found = store.subgraph(center_id, depth, types or [], node_cap)
        if found is None:
            raise HTTPException(404, f"Node not found: {center_id!r}")
        return SubgraphOut(
            nodes=[GraphNodeOut(**asdict(n)) for n in found.nodes],
            relationships=relationships_out(found.relationships),
            truncated=found.truncated,
        )

    @router.get("/overview", response_model=OverviewOut)
    def overview(
        limit: Annotated[
            int | None, Query(ge=1, description="At most this many nodes; the server's cap if larger")
        ] = None,
    ) -> OverviewOut:
        """The most-connected nodes and every edge among them (#142)."""
        with _graph_errors():
            found = store.overview(min(limit or overview_cap, overview_cap))
        return OverviewOut(
            nodes=[GraphNodeOut(**asdict(n)) for n in found.nodes],
            relationships=relationships_out(found.relationships),
            truncated=found.truncated,
            total_nodes=found.total_nodes,
        )

    @router.get("/search", response_model=SearchOut)
    def search(
        q: Annotated[str, Query(min_length=1)],
        limit: Annotated[int, Query(ge=1, le=50)] = 20,
    ) -> SearchOut:
        with _graph_errors():
            nodes = store.search(q, limit)
        return SearchOut(nodes=[GraphNodeOut(**asdict(n)) for n in nodes])

    @router.get("/documents", response_model=DocumentNodesListOut)
    def documents(doc_id: Annotated[list[str], Query(max_length=DOCUMENT_PAGE_CAP)]) -> DocumentNodesListOut:
        """What each of these documents has in the graph (#211)."""
        with _graph_errors():
            found = store.count_by_document(doc_id)
        nothing = DocumentNodes(requirements=0, nodes=0, type=None)
        return DocumentNodesListOut(
            documents=[DocumentNodesOut(doc_id=d, **asdict(found.get(d, nothing))) for d in doc_id]
        )

    @router.get("/document", response_model=SubgraphOut)
    def document(doc_id: str) -> SubgraphOut:
        """One document's nodes and the edges among them (#211)."""
        with _graph_errors():
            found = store.document(doc_id, node_cap)
        if found is None:
            raise HTTPException(404, "This document has nothing in the graph")
        return SubgraphOut(
            nodes=[GraphNodeOut(**asdict(n)) for n in found.nodes],
            relationships=relationships_out(found.relationships),
            truncated=found.truncated,
        )

    @router.post("/relationships", response_model=RelationshipWriteOut)
    def create_relationship(payload: CreateRelationshipRequest) -> RelationshipWriteOut:
        _check_type(payload.type)
        with _graph_errors():
            for node_id in (payload.from_id, payload.to_id):
                if not store.node_exists(node_id):
                    raise HTTPException(404, f"Node not found: {node_id!r}")
            edge = store.find(payload.from_id, payload.to_id, payload.type)
            log("create", payload.type, payload.from_id, payload.to_id, edge.rule_id if edge else None)
            relationship, created = store.curate(payload.from_id, payload.to_id, payload.type)
        return RelationshipWriteOut(relationship=relationship_out(relationship), created=created)

    @router.put("/relationships/{relationship_id}", response_model=GraphRelationshipOut)
    def retype_relationship(
        relationship_id: str, payload: RetypeRelationshipRequest
    ) -> GraphRelationshipOut:
        """The returned edge has a new id when the type changed."""
        _check_type(payload.type)
        with _graph_errors():
            edge = existing(relationship_id)
            if edge.type == payload.type:
                # Confirming the edge. A "retype" row would tombstone it.
                log("create", edge.type, edge.from_id, edge.to_id, edge.rule_id)
                updated, _created = store.curate(edge.from_id, edge.to_id, edge.type)
            else:
                log("retype", edge.type, edge.from_id, edge.to_id, edge.rule_id)
                updated = store.retype(relationship_id, payload.type)
        return relationship_out(updated)

    @router.delete("/relationships/{relationship_id}", status_code=204)
    def delete_relationship(relationship_id: str) -> None:
        with _graph_errors():
            edge = existing(relationship_id)
            log("delete", edge.type, edge.from_id, edge.to_id, edge.rule_id)
            store.delete(relationship_id)

    return router
