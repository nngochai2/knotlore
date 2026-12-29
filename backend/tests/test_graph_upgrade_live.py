"""The shared node label and its upgrade, against a real Neo4j (ADR-0050, #191).

A graph written by an earlier version is the same graph without the label and
the indexes, so `_as_earlier_version` takes them off what the sink wrote."""

from __future__ import annotations

from typing import Any

import pytest

from app.db import graph_schema
from app.db.graph_store import Neo4jGraphStore
from app.db.neo4j_client import get_driver
from app.pipeline.sinks.base import GraphUpgradeError
from app.pipeline.sinks.neo4j import Neo4jSink
from app.pipeline.types import Entity, ExtractionResult, Relationship

pytestmark = [pytest.mark.neo4j, pytest.mark.usefixtures("live_neo4j")]

LABEL = "_Knotlore"


def _run(query: str, **params: Any) -> list[dict[str, Any]]:
    with get_driver().session() as session:
        return session.run(query, **params).data()


def _drop_indexes() -> None:
    for row in _run("SHOW INDEXES YIELD name, type WHERE type <> 'LOOKUP' RETURN name"):
        _run(f"DROP INDEX {row['name']}")


@pytest.fixture(autouse=True)
def _no_indexes(live_neo4j: None) -> None:
    _drop_indexes()


def _doc(doc_id: str, files: list[str], *, links: list[str] | None = None) -> ExtractionResult:
    """A commit changing `files`, plus links to nodes no document has written."""
    return ExtractionResult(
        doc_id=doc_id,
        content_hash=f"hash-{doc_id}",
        entities=(
            Entity(doc_id, "COMMIT", doc_id, "explicit"),
            *(Entity(f, "SOURCE_FILE", f, "explicit", properties={"path": f}) for f in files),
        ),
        relationships=(
            *(Relationship(doc_id, f, "CHANGES", "explicit") for f in files),
            *(Relationship(doc_id, other, "LINKS_TO", "explicit") for other in links or []),
        ),
    )


def _write(doc_id: str, result: ExtractionResult) -> None:
    sink = Neo4jSink()
    sink.delete_non_curated_for_doc(doc_id, keep=[e.id for e in result.entities])
    sink.write(doc_id, result)


def _as_earlier_version() -> None:
    _run(f"MATCH (n:{LABEL}) REMOVE n:{LABEL}")
    _drop_indexes()


def _unlabelled() -> list[str]:
    return [r["id"] for r in _run(f"MATCH (n) WHERE NOT n:{LABEL} RETURN n.id AS id ORDER BY id")]


def _duplicate_ids() -> list[str]:
    return [r["id"] for r in _run("MATCH (n) WITH n.id AS id, count(*) AS c WHERE c > 1 RETURN id")]


def _graph() -> tuple[list[Any], list[Any]]:
    nodes = _run(
        f"MATCH (n) RETURN n.id AS id, [l IN labels(n) WHERE l <> '{LABEL}'] AS labels, "
        "keys(n) AS keys ORDER BY id"
    )
    for node in nodes:
        node["keys"] = sorted(node["keys"])
    rels = _run("MATCH (a)-[r]->(b) RETURN a.id AS a, type(r) AS t, b.id AS b, r.origin AS o ORDER BY a, t, b")
    return nodes, rels


def _old_graph() -> None:
    _write("c1", _doc("c1", ["f1", "f2"], links=["later"]))
    _write("c2", _doc("c2", ["f2"]))
    _as_earlier_version()


def test_every_node_the_sink_writes_carries_the_label_and_the_indexes_exist() -> None:
    _write("c1", _doc("c1", ["f1"], links=["later"]))

    assert _unlabelled() == []
    names = {r["name"] for r in _run("SHOW INDEXES YIELD name, state WHERE state = 'ONLINE' RETURN name")}
    assert {"knotlore_node_id", "knotlore_node_source_doc", "knotlore_rel_source_doc_CHANGES",
            "knotlore_rel_orphaned_CHANGES"} <= names


def test_a_graph_written_by_an_earlier_version_is_upgraded_before_it_is_written_to() -> None:
    _old_graph()
    before = _graph()

    _write("c2", _doc("c2", ["f2"]))

    assert _unlabelled() == []
    assert _duplicate_ids() == []
    assert _graph() == before


def test_the_upgrade_can_be_repeated_and_finishes_one_that_was_interrupted() -> None:
    _old_graph()
    _run(f"MATCH (n) WHERE n.id IN ['c1', 'f1'] SET n:{LABEL}")

    Neo4jSink().prepare()
    Neo4jSink().prepare()

    assert _unlabelled() == []
    assert _duplicate_ids() == []


def test_unlabelled_nodes_that_appear_later_are_labelled_by_the_next_run() -> None:
    _write("c1", _doc("c1", ["f1"]))
    # What an earlier version, or a restored backup, would bring in.
    _run("CREATE (:COMMIT {id: 'c9', source_doc: 'c9', origin: 'explicit', schema_version: '1.3.0'})")

    _write("c9", _doc("c9", ["f1"]))

    assert _unlabelled() == []
    assert _duplicate_ids() == []


def test_a_node_whose_rewrite_failed_after_its_cleanup_is_still_labelled() -> None:
    _write("c1", _doc("c1", ["f1"]))
    Neo4jSink().delete_non_curated_for_doc("c1", keep=["c1"])
    _as_earlier_version()

    Neo4jSink().prepare()

    assert _run(f"MATCH (n:{LABEL} {{id: 'c1'}}) RETURN count(n) AS c") == [{"c": 1}]


def test_nodes_knotlore_did_not_write_are_left_alone() -> None:
    _run("CREATE (:Person {id: 'p1'}), (:NOTE {id: 'n1'}), ({id: 'x', colour: 'red'}), (:Thing)")
    _run("CREATE ({id: 'y'})-[:KNOWS]->({id: 'z'})")

    Neo4jSink().prepare()

    assert _run(f"MATCH (n:{LABEL}) RETURN n.id AS id") == []


def test_the_graph_store_reads_a_graph_that_has_not_been_upgraded() -> None:
    _old_graph()
    store = Neo4jGraphStore()

    assert store.node_exists("c1")
    subgraph = store.subgraph("c1", 1, [], 10)
    assert subgraph is not None
    assert sorted(n.id for n in subgraph.nodes) == ["c1", "f1", "f2", "later"]
    # A partly upgraded graph is the same.
    _run(f"MATCH (n {{id: 'f1'}}) SET n:{LABEL}")
    assert store.node_exists("c1")
    assert sorted(n.id for n in store.overview(10).nodes) == ["c1", "c2", "f1", "f2", "later"]
    assert _unlabelled() != [], "reading must not upgrade"


def test_a_failed_upgrade_stops_the_write(monkeypatch: pytest.MonkeyPatch) -> None:
    _old_graph()

    def fail(session: Any) -> Any:
        raise RuntimeError("disk full")

    monkeypatch.setattr(graph_schema, "_label_nodes", fail)

    with pytest.raises(GraphUpgradeError, match="disk full"):
        Neo4jSink().write("c3", _doc("c3", ["f1"]))

    assert _run("MATCH (n {id: 'c3'}) RETURN count(n) AS c") == [{"c": 0}]


def test_a_relationship_type_outside_the_schema_is_still_cleaned_up() -> None:
    result = ExtractionResult(
        doc_id="d",
        content_hash="h",
        entities=(Entity("d", "NOTE", "d", "extracted"),),
        relationships=(Relationship("d", "other", "OWNS", "explicit"),),
    )
    _write("d", result)

    Neo4jSink().delete_non_curated_for_doc("d")

    assert _run("MATCH ()-[r]->() RETURN count(r) AS c") == [{"c": 0}]
