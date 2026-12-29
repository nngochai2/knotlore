"""Neo4jSink against a real Neo4j (ADR-0038): the Cypher behaviour that
`test_neo4j_sink.py`'s fake session can only assume.

- `SET n.x = null` removes the property, which is how a shared node is
  stripped of `source_doc`/`content_hash` (ADR-0036);
- the `SOURCE_FILE` clean-up deletes a shared node only once nothing links
  it, and a curated edge keeps it alive.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from threading import Thread
from typing import Any

import pytest

from app.db.neo4j_client import get_driver
from app.pipeline.sinks.neo4j import Neo4jSink
from app.pipeline.types import Entity, ExtractionResult, Relationship

pytestmark = [pytest.mark.neo4j, pytest.mark.usefixtures("live_neo4j")]


def _issue_doc(doc_id: str, issue_id: str, file_ids: list[str]) -> ExtractionResult:
    entities = [Entity(id=issue_id, type="ISSUE", name=issue_id, origin="explicit")]
    entities += [
        Entity(id=f, type="SOURCE_FILE", name=f, origin="explicit", properties={"path": f}) for f in file_ids
    ]
    relationships = [
        Relationship(from_id=issue_id, to_id=f, type="CHANGES", origin="explicit", properties={"via": "attachment x.diff"})
        for f in file_ids
    ]
    return ExtractionResult(
        doc_id=doc_id, content_hash=f"hash-{doc_id}", entities=entities, relationships=relationships
    )


def _node(node_id: str) -> dict[str, Any] | None:
    with get_driver().session() as session:
        record = session.run("MATCH (n {id: $id}) RETURN properties(n) AS p", id=node_id).single()
    return None if record is None else dict(record["p"])


def test_a_shared_node_carries_no_owner_and_a_rewrite_strips_a_legacy_one() -> None:
    with get_driver().session() as session:
        # A pre-1.2.0 write stamped the file with an owner.
        session.run(
            "CREATE (:SOURCE_FILE {id: 'f1', source_doc: 'old', content_hash: 'h', origin: 'explicit'})"
        ).consume()

    Neo4jSink().write("wi1", _issue_doc("wi1", "i1", ["f1", "f2"]))

    for file_id in ("f1", "f2"):
        props = _node(file_id)
        assert props is not None
        assert "source_doc" not in props
        assert "content_hash" not in props
        # Explicit entities have no rule_id; the null write removes it too.
        assert "rule_id" not in props
    issue = _node("i1")
    assert issue is not None and issue["source_doc"] == "wi1"


def test_the_shared_node_clean_up_deletes_only_unlinked_files() -> None:
    sink = Neo4jSink()
    sink.write("wi1", _issue_doc("wi1", "i1", ["shared", "only1"]))
    sink.write("wi2", _issue_doc("wi2", "i2", ["shared"]))

    sink.delete_non_curated_for_doc("wi1")

    assert _node("i1") is None
    assert _node("only1") is None
    shared = _node("shared")
    assert shared is not None, "wi2 still links the file"

    sink.delete_non_curated_for_doc("wi2")
    assert _node("shared") is None


def test_a_map_property_is_stored_as_sorted_json() -> None:
    # Neo4j properties can't hold maps; the docx rule engine's
    # `named_extractions` is one (dict[str, list[str]]).
    requirement = Entity(
        id="r1",
        type="REQUIREMENT",
        name="BR01",
        origin="extracted",
        rule_id="row",
        properties={"req_id": "BR01", "named_extractions": {"views": ["VW_A"], "fields": []}},
    )
    Neo4jSink().write("d", ExtractionResult(doc_id="d", content_hash="h", entities=[requirement], relationships=[]))

    props = _node("r1")
    assert props is not None
    assert props["named_extractions"] == '{"fields": [], "views": ["VW_A"]}'


def test_a_curated_edge_keeps_a_shared_file_alive() -> None:
    sink = Neo4jSink()
    sink.write("wi1", _issue_doc("wi1", "i1", ["f"]))
    with get_driver().session() as session:
        session.run(
            "MATCH (f {id: 'f'}) CREATE (:NOTE {id: 'note', origin: 'curated'})-[:RELATES_TO {origin: 'curated'}]->(f)"
        ).consume()

    sink.delete_non_curated_for_doc("wi1")

    assert _node("i1") is None
    assert _node("f") is not None


def test_cleanup_leaves_a_shared_node_it_did_not_unlink() -> None:
    # A file with no edge yet is what another job's write looks like between
    # its node query and its relationship query: jobs run concurrently.
    file = Entity(id="f", type="SOURCE_FILE", name="f", origin="explicit")
    Neo4jSink().write("other", ExtractionResult(doc_id="other", content_hash="h", entities=[file]))

    Neo4jSink().delete_non_curated_for_doc("unrelated")

    assert _node("f") is not None


def test_cleanup_before_a_rewrite_collects_only_the_files_the_document_dropped() -> None:
    sink = Neo4jSink()
    sink.write("wi1", _issue_doc("wi1", "i1", ["kept", "dropped"]))

    sink.delete_non_curated_for_doc("wi1", keep=["i1", "kept"])

    assert _node("kept") is not None
    assert _node("dropped") is None


class _CollectingMidWrite:
    """A driver whose session starts another job's cleanup between the node
    query and the first relationship query of a write."""

    def __init__(self, cleanup: Thread) -> None:
        self._cleanup = cleanup

    @contextmanager
    def session(self) -> Iterator[Any]:
        with get_driver().session() as session:
            run, cleanup = session.run, self._cleanup

            def run_after_cleanup(cypher: str, **params: Any) -> Any:
                if "MERGE (src" in cypher and cleanup.ident is None:
                    cleanup.start()
                    # Long enough to finish, unless it waits for this write.
                    cleanup.join(timeout=2)
                return run(cypher, **params)

            session.run = run_after_cleanup  # type: ignore[method-assign]
            yield session


def test_a_cleanup_running_alongside_a_write_cannot_take_its_shared_node() -> None:
    # "old" holds the only other edge into the file, so its removal collects
    # it. The write's own edge isn't there yet between its two queries.
    Neo4jSink().write("old", _issue_doc("old", "i0", ["f"]))
    cleanup = Thread(target=Neo4jSink().delete_non_curated_for_doc, args=("old",))

    Neo4jSink(driver=_CollectingMidWrite(cleanup)).write("wi1", _issue_doc("wi1", "i1", ["f"]))
    cleanup.join(timeout=10)

    assert not cleanup.is_alive()
    assert _node("i0") is None  # the cleanup did run
    with get_driver().session() as session:
        row = session.run("MATCH (n {id: 'f'}) RETURN labels(n) AS labels, n.path AS path").single()
    assert row is not None and (sorted(row["labels"]), row["path"]) == (["SOURCE_FILE", "_Knotlore"], "f")
