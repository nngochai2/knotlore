"""The shared node label, its indexes, and the upgrade of a graph written
without them (ADR-0050). Sessions come from `neo4j_client` (spec §6.5).

The upgrade keeps no record of having run: it looks for unlabelled nodes every
time, since an earlier version or a restored backup can bring some in. Each
step is safe to repeat and to interrupt.
"""

from __future__ import annotations

import importlib
import logging
import re
import threading
from typing import Any

from app.db.neo4j_client import UNAVAILABLE_ERRORS, get_driver

_kg_schema = importlib.import_module("kg-schema")

NODE_LABEL: str = _kg_schema.NODE_LABEL

# Held while this process upgrades, and by the sink while it writes.
GRAPH_LOCK = threading.Lock()

_BATCH = 10_000
_ATTEMPTS = 3
_INDEX_TIMEOUT_SECONDS = 600
# A relationship type is spliced into Cypher.
_REL_TYPE_RE = re.compile(r"[A-Z_]+")

_log = logging.getLogger(__name__)

# Knotlore's nodes among those without the label, in a database that may hold
# others: a node of an entity type that the sink stamped, or an endpoint written
# before its document, which has nothing but an `id`, and either a Knotlore edge
# (they all have an `origin`) or none left.
_UNLABELLED = (
    f"MATCH (n) WHERE NOT n:{NODE_LABEL} AND n.id IS NOT NULL AND ("
    "(any(l IN labels(n) WHERE l IN $types) "
    "AND (n.schema_version IS NOT NULL OR n.source_doc IS NOT NULL)) "
    "OR (size(labels(n)) = 0 AND keys(n) = ['id'] AND (NOT EXISTS { MATCH (n)--() } "
    "OR EXISTS { MATCH (n)-[r]-() WHERE r.origin IN ['extracted', 'explicit', 'curated'] }))) "
)


def is_fully_labelled(session: Any) -> bool:
    """Whether every node has the label, so a read may match by it. Two counts
    Neo4j keeps, so no scan. False in a database that also holds other data:
    reads there match without the label, which is right but unindexed."""
    every = session.run("MATCH (n) RETURN count(n) AS c").single()["c"]
    labelled = session.run(f"MATCH (n:{NODE_LABEL}) RETURN count(n) AS c").single()["c"]
    return bool(every == labelled)


def _label_nodes(session: Any) -> None:
    query = f"{_UNLABELLED}CALL (n) {{ SET n:{NODE_LABEL} }} IN TRANSACTIONS OF {_BATCH} ROWS"
    for attempt in range(1, _ATTEMPTS + 1):
        try:
            session.run(query, types=list(_kg_schema.ENTITY_TYPES)).consume()
            return
        except UNAVAILABLE_ERRORS:
            raise
        except Exception:
            # `cli.py` beside the server labels the same nodes, and one of the
            # two can lose a deadlock. What is done stays done.
            if attempt == _ATTEMPTS:
                raise


def create_relationship_indexes(session: Any, rel_type: str) -> None:
    """By `source_doc`, for cleanup, and by `orphaned`, so clearing that flag
    doesn't walk every edge of a much-linked node."""
    for prop in ("source_doc", "orphaned"):
        session.run(
            f"CREATE INDEX knotlore_rel_{prop}_{rel_type} IF NOT EXISTS "
            f"FOR ()-[r:{rel_type}]-() ON (r.{prop})"
        ).consume()


def _relationship_types(session: Any) -> tuple[str, ...]:
    """kg-schema's types, and any other the graph has a Knotlore edge of: a
    rule file written by hand can name one."""
    types = list(_kg_schema.RELATIONSHIP_TYPES)
    found = [row["relationshipType"] for row in session.run("CALL db.relationshipTypes()")]
    for name in found:
        if name in types or not _REL_TYPE_RE.fullmatch(name):
            continue
        if session.run(f"MATCH ()-[r:{name}]->() WHERE r.schema_version IS NOT NULL RETURN 1 LIMIT 1").single():
            types.append(name)
    return tuple(types)


def upgrade(session: Any) -> tuple[str, ...]:
    """Labels Knotlore's unlabelled nodes, creates the missing indexes and
    waits for them. Returns the relationship types that are indexed."""
    if not is_fully_labelled(session):
        _label_nodes(session)
    for prop in ("id", "source_doc"):
        session.run(
            f"CREATE INDEX knotlore_node_{prop} IF NOT EXISTS FOR (n:{NODE_LABEL}) ON (n.{prop})"
        ).consume()
    types = _relationship_types(session)
    for rel_type in types:
        create_relationship_indexes(session, rel_type)
    session.run("CALL db.awaitIndexes($seconds)", seconds=_INDEX_TIMEOUT_SECONDS).consume()
    return types


def upgrade_at_startup() -> None:
    """So the graph page and the MCP server are quick before the first run.
    A run upgrades again, and reports what goes wrong, so this only logs."""
    try:
        with GRAPH_LOCK, get_driver().session() as session:
            upgrade(session)
    except KeyError:
        pass  # Neo4j isn't configured.
    except Exception as exc:
        _log.warning("Couldn't upgrade the graph at startup; the next run will try again: %s", exc)
