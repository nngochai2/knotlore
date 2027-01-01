"""The Graph API's reads and corrections against Neo4j (#12; spec §8, §6.2).
Sessions come from `neo4j_client` (spec §6.5); the queries live here.

Nodes are matched by their `id` property, as the sink writes them, and by the
shared label when the whole graph has it (ADR-0050). An edge is
addressed by Neo4j's `elementId`, which is also what an orphan flag carries.
"""

from __future__ import annotations

import importlib
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Protocol

from app.db.graph_schema import NODE_LABEL, is_fully_labelled
from app.db.neo4j_client import UNAVAILABLE_ERRORS, get_driver

_kg_schema = importlib.import_module("kg-schema")

# Properties that have their own field on a node or relationship.
_NODE_FIELDS = ("id", "name", "origin", "rule_id", "source_doc")
_RELATIONSHIP_FIELDS = ("origin", "rule_id", "source_doc")


class GraphUnavailableError(Exception):
    """Neo4j isn't configured or can't be reached."""


@dataclass(frozen=True)
class GraphNode:
    id: str
    # `None` for a node only ever seen as an edge's endpoint.
    type: str | None
    name: str
    origin: str | None
    rule_id: str | None
    source_doc: str | None
    properties: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class GraphRelationship:
    id: str
    from_id: str
    to_id: str
    type: str
    origin: str
    rule_id: str | None
    source_doc: str | None
    properties: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Subgraph:
    nodes: tuple[GraphNode, ...]
    relationships: tuple[GraphRelationship, ...]
    truncated: bool


@dataclass(frozen=True)
class Overview(Subgraph):
    # How many nodes the whole graph has, so a cut overview can say so.
    total_nodes: int


@dataclass(frozen=True)
class DocumentNodes:
    """What one document has in the graph (#211)."""

    # Nodes with a requirement ID, among all it has.
    requirements: int
    nodes: int
    # The type of the node that is the document itself (an Obsidian note).
    type: str | None


class GraphStore(Protocol):
    def node_exists(self, node_id: str) -> bool: ...

    def subgraph(self, center_id: str, depth: int, types: list[str], limit: int) -> Subgraph | None:
        """The nodes within `depth` hops of `center_id`, at most `limit` of
        them, and every edge among them; `None` for an unknown center.
        A non-empty `types` limits the neighbours to those entity types."""
        ...

    def overview(self, limit: int) -> Overview:
        """The `limit` nodes with the most relationships, and every edge
        among them (#142). Ties go to the lower id, so it's repeatable."""
        ...

    def search(self, query: str, limit: int) -> list[GraphNode]: ...

    def count_by_document(self, doc_ids: list[str]) -> dict[str, DocumentNodes]:
        """Those of `doc_ids` that have nodes of their own."""
        ...

    def document(self, doc_id: str, limit: int) -> Subgraph | None:
        """At most `limit` of the document's nodes and every edge among them;
        `None` when it has none."""
        ...

    def relationship(self, relationship_id: str) -> GraphRelationship | None: ...

    def find(self, from_id: str, to_id: str, rel_type: str) -> GraphRelationship | None: ...

    def curate(self, from_id: str, to_id: str, rel_type: str) -> tuple[GraphRelationship, bool]:
        """Make this edge curated, creating it if there is none (ADR-0011).
        Returns it, and whether it was created."""
        ...

    def retype(self, relationship_id: str, rel_type: str) -> GraphRelationship:
        """Replace an edge with a curated one of another type, keeping its
        other properties. Neo4j can't change a type, so its id changes."""
        ...

    def delete(self, relationship_id: str) -> None: ...


# `rel_type` is interpolated into Cypher, which can't parameterise it. Only a
# type from kg-schema ever gets there.
def _checked_type(rel_type: str) -> str:
    if rel_type not in _kg_schema.RELATIONSHIP_TYPES:
        raise ValueError(f"not a kg-schema relationship type: {rel_type!r}")
    return rel_type


_RELATIONSHIP_RETURN = (
    "RETURN elementId(r) AS id, a.id AS from_id, b.id AS to_id, type(r) AS type, "
    "properties(r) AS props"
)
_NODE_RETURN = "RETURN n.id AS id, labels(n) AS labels, properties(n) AS props"

# A curated edge has no document, content hash or rule behind it (spec §5).
_CURATE = (
    "SET r.origin = 'curated', r.updated_at = $now, r.schema_version = $version\n"
    "REMOVE r.source_doc, r.content_hash, r.rule_id"
)


def _node(record: Any) -> GraphNode:
    props = dict(record["props"])
    labels = [label for label in record["labels"] if label in _kg_schema.ENTITY_TYPES]
    return GraphNode(
        id=record["id"],
        type=labels[0] if labels else None,
        name=props.get("name") or record["id"],
        origin=props.get("origin"),
        rule_id=props.get("rule_id"),
        source_doc=props.get("source_doc"),
        properties={k: v for k, v in props.items() if k not in _NODE_FIELDS},
    )


def _relationship(record: Any) -> GraphRelationship:
    props = dict(record["props"])
    return GraphRelationship(
        id=record["id"],
        from_id=record["from_id"],
        to_id=record["to_id"],
        type=record["type"],
        origin=props.get("origin", "extracted"),
        rule_id=props.get("rule_id"),
        source_doc=props.get("source_doc"),
        properties={k: v for k, v in props.items() if k not in _RELATIONSHIP_FIELDS},
    )


def _node_pattern(session: Any) -> str:
    """The label to match nodes by, or none for a graph not (wholly) upgraded,
    which a read leaves as it is."""
    return f":{NODE_LABEL}" if is_fully_labelled(session) else ""


def _among(session: Any, ids: list[str]) -> tuple[tuple[GraphNode, ...], tuple[GraphRelationship, ...]]:
    """The nodes with these ids, and every edge between two of them."""
    node = _node_pattern(session)
    nodes = tuple(
        _node(record) for record in session.run(f"MATCH (n{node}) WHERE n.id IN $ids {_NODE_RETURN}", ids=ids)
    )
    relationships = tuple(
        _relationship(record)
        for record in session.run(
            f"MATCH (a{node})-[r]->(b{node}) WHERE a.id IN $ids AND b.id IN $ids {_RELATIONSHIP_RETURN}", ids=ids
        )
    )
    return nodes, relationships


@contextmanager
def _session() -> Iterator[Any]:
    try:
        with get_driver().session() as session:
            yield session
    except KeyError as exc:  # get_driver reads NEO4J_URI and friends
        raise GraphUnavailableError(f"Neo4j isn't configured: {exc.args[0]} is not set") from exc
    except UNAVAILABLE_ERRORS as exc:
        raise GraphUnavailableError(f"Neo4j is unavailable: {exc}") from exc


class Neo4jGraphStore:
    def node_exists(self, node_id: str) -> bool:
        with _session() as session:
            node = _node_pattern(session)
            found = session.run(f"MATCH (n{node} {{id: $id}}) RETURN 1 LIMIT 1", id=node_id).single()
        return found is not None

    def subgraph(self, center_id: str, depth: int, types: list[str], limit: int) -> Subgraph | None:
        with _session() as session:
            node = _node_pattern(session)
            if session.run(f"MATCH (n{node} {{id: $id}}) RETURN 1 LIMIT 1", id=center_id).single() is None:
                return None
            ids = [center_id]
            frontier = [center_id]
            truncated = False
            for _ in range(depth):
                room = limit - len(ids)
                # One more than fits, so a full result is told from a cut one.
                found = [
                    record["id"]
                    for record in session.run(
                        f"MATCH (a{node})--(b) WHERE a.id IN $frontier AND NOT b.id IN $seen "
                        "AND (size($types) = 0 OR any(l IN labels(b) WHERE l IN $types)) "
                        "RETURN DISTINCT b.id AS id ORDER BY id LIMIT $take",
                        frontier=frontier,
                        seen=ids,
                        types=types,
                        take=room + 1,
                    )
                ]
                truncated = len(found) > room
                frontier = found[:room]
                ids += frontier
                if truncated or not frontier:
                    break
            nodes, relationships = _among(session, ids)
        return Subgraph(nodes=nodes, relationships=relationships, truncated=truncated)

    def overview(self, limit: int) -> Overview:
        with _session() as session:
            node = _node_pattern(session)
            count = f"MATCH (n{node}) WHERE n.id IS NOT NULL RETURN count(n) AS total"
            total = session.run(count).single()["total"]
            ids = [
                record["id"]
                for record in session.run(
                    f"MATCH (n{node}) WHERE n.id IS NOT NULL "
                    "WITH n, COUNT { (n)--() } AS degree ORDER BY degree DESC, n.id LIMIT $limit "
                    "RETURN n.id AS id",
                    limit=limit,
                )
            ]
            nodes, relationships = _among(session, ids)
        return Overview(nodes=nodes, relationships=relationships, truncated=total > len(ids), total_nodes=total)

    def count_by_document(self, doc_ids: list[str]) -> dict[str, DocumentNodes]:
        with _session() as session:
            records = session.run(
                f"MATCH (n{_node_pattern(session)}) WHERE n.source_doc IN $ids "
                "RETURN n.source_doc AS doc, count(n) AS nodes, count(n.req_id) AS requirements, "
                "collect(CASE WHEN n.id = n.source_doc THEN labels(n) END) AS own",
                ids=doc_ids,
            )
            found = {}
            for record in records:
                types = [label for labels in record["own"] for label in labels if label in _kg_schema.ENTITY_TYPES]
                found[record["doc"]] = DocumentNodes(
                    requirements=record["requirements"], nodes=record["nodes"], type=types[0] if types else None
                )
        return found

    def document(self, doc_id: str, limit: int) -> Subgraph | None:
        with _session() as session:
            # One more than fits, so a full result is told from a cut one.
            ids = [
                record["id"]
                for record in session.run(
                    f"MATCH (n{_node_pattern(session)}) WHERE n.source_doc = $doc AND n.id IS NOT NULL "
                    "RETURN n.id AS id ORDER BY n.req_id, n.name, n.id LIMIT $limit",
                    doc=doc_id,
                    limit=limit + 1,
                )
            ]
            if not ids:
                return None
            nodes, relationships = _among(session, ids[:limit])
        return Subgraph(nodes=nodes, relationships=relationships, truncated=len(ids) > limit)

    def search(self, query: str, limit: int) -> list[GraphNode]:
        """Nodes whose name or requirement ID contains `query`, or whose work
        item ID is `query`; exact and prefix name matches first."""
        with _session() as session:
            records = session.run(
                f"MATCH (n{_node_pattern(session)}) WHERE n.id IS NOT NULL "
                "WITH n, toLower(coalesce(n.name, '')) AS name "
                "WHERE name CONTAINS $q OR toLower(coalesce(n.req_id, '')) CONTAINS $q "
                "OR toString(n.work_item_id) = $q "
                "WITH n, name ORDER BY CASE WHEN name = $q THEN 0 "
                "WHEN name STARTS WITH $q THEN 1 ELSE 2 END, name, n.id LIMIT $limit "
                f"{_NODE_RETURN}",
                q=query.lower(),
                limit=limit,
            )
            return [_node(record) for record in records]

    def relationship(self, relationship_id: str) -> GraphRelationship | None:
        with _session() as session:
            record = session.run(
                f"MATCH (a)-[r]->(b) WHERE elementId(r) = $id {_RELATIONSHIP_RETURN}",
                id=relationship_id,
            ).single()
        return None if record is None else _relationship(record)

    def find(self, from_id: str, to_id: str, rel_type: str) -> GraphRelationship | None:
        with _session() as session:
            node = _node_pattern(session)
            record = session.run(
                f"MATCH (a{node} {{id: $from_id}})-[r:{_checked_type(rel_type)}]->(b{node} {{id: $to_id}}) "
                f"{_RELATIONSHIP_RETURN} LIMIT 1",
                from_id=from_id,
                to_id=to_id,
            ).single()
        return None if record is None else _relationship(record)

    def curate(self, from_id: str, to_id: str, rel_type: str) -> tuple[GraphRelationship, bool]:
        with _session() as session:
            node = _node_pattern(session)
            record = session.run(
                f"MATCH (a{node} {{id: $from_id}}) MATCH (b{node} {{id: $to_id}}) "
                f"MERGE (a)-[r:{_checked_type(rel_type)}]->(b) "
                "ON CREATE SET r.created_at = $now "
                # Every edge already in the graph has an origin.
                "WITH a, b, r, r.origin IS NULL AS created\n"
                f"{_CURATE}\n"
                f"{_RELATIONSHIP_RETURN}, created",
                from_id=from_id,
                to_id=to_id,
                now=datetime.now(UTC).isoformat(),
                version=_kg_schema.SCHEMA_VERSION,
            ).single()
        return _relationship(record), record["created"]

    def retype(self, relationship_id: str, rel_type: str) -> GraphRelationship:
        with _session() as session:
            record = session.run(
                "MATCH (a)-[old]->(b) WHERE elementId(old) = $id "
                f"MERGE (a)-[r:{_checked_type(rel_type)}]->(b) "
                "ON CREATE SET r = properties(old) "
                "DELETE old "
                "WITH a, b, r\n"
                f"{_CURATE}\n"
                f"{_RELATIONSHIP_RETURN}",
                id=relationship_id,
                now=datetime.now(UTC).isoformat(),
                version=_kg_schema.SCHEMA_VERSION,
            ).single()
        return _relationship(record)

    def delete(self, relationship_id: str) -> None:
        with _session() as session:
            session.run(
                "MATCH ()-[r]->() WHERE elementId(r) = $id DELETE r", id=relationship_id
            ).consume()
