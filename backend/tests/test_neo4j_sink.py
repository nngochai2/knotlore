"""Tests for the Neo4j sink against a fake driver/session double that
records the Cypher + parameters it's given. There's no live Neo4j available
in this environment (Docker Desktop's engine isn't running), so this
verifies the sink assembles correct queries and parameter rows rather than
actual graph-database semantics — real verification happens against the
docker-compose Neo4j once that's runnable.
"""

import importlib

import pytest

from app.db import graph_schema
from app.pipeline.sinks.neo4j import Neo4jSink
from app.pipeline.types import Entity, ExtractionResult, Relationship

_kg = importlib.import_module("kg-schema")


@pytest.fixture(autouse=True)
def _upgraded_graph(monkeypatch):
    """The upgrade is tested against a real Neo4j."""
    monkeypatch.setattr(graph_schema, "upgrade", lambda session: _kg.RELATIONSHIP_TYPES)


class FakeResult:
    def __init__(self, record=None, records=None):
        self._record = record
        # Real `neo4j.Result` is iterable (yields `Record`s); orphan
        # detection iterates rather than calling `.single()`, so this fake
        # needs to support both call shapes. Defaults to no rows.
        self._records = records if records is not None else []

    def single(self):
        return self._record

    def __iter__(self):
        return iter(self._records)


class FakeSession:
    def __init__(self, run_results=None):
        self.queries: list[tuple[str, dict]] = []
        self._run_results = run_results or []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def run(self, cypher, **params):
        self.queries.append((cypher, params))
        if self._run_results:
            return self._run_results.pop(0)
        return FakeResult()


def _batches(driver):
    """The entity and relationship batch queries `write()` ran, without the
    orphan-clearing query that follows them (#95)."""
    return [(cypher, params) for cypher, params in driver.session_obj.queries if "rows" in params]


class FakeDriver:
    def __init__(self, run_results=None):
        self.session_obj = FakeSession(run_results)

    def session(self):
        return self.session_obj


def _entity(entity_id: str, entity_type: str, name: str, rule_id: str | None = "subfolder:architecture"):
    return Entity(
        id=entity_id,
        type=entity_type,
        name=name,
        origin="extracted",
        rule_id=rule_id,
        properties={"subfolder": "architecture"},
    )


def _relationship(from_id: str, to_id: str, rel_type: str = "DEPENDS_ON"):
    return Relationship(
        from_id=from_id,
        to_id=to_id,
        type=rel_type,
        origin="explicit",
        rule_id=None,
        properties={"alias": "Auth", "context": "depends on Auth"},
    )


def test_write_merges_entities_grouped_by_dynamic_label():
    driver = FakeDriver()
    sink = Neo4jSink(driver=driver)
    result = ExtractionResult(
        doc_id="doc1",
        content_hash="hash1",
        entities=(_entity("n1", "ARCHITECTURE", "Auth Service"),),
    )

    report = sink.write("doc1", result)

    queries = _batches(driver)
    assert len(queries) == 1
    cypher, params = queries[0]
    assert "MERGE (n:_Knotlore {id: row.id})" in cypher
    assert "n:ARCHITECTURE" in cypher
    row = params["rows"][0]
    assert row["id"] == "n1"
    assert row["name"] == "Auth Service"
    assert row["origin"] == "extracted"
    assert row["rule_id"] == "subfolder:architecture"
    assert row["source_doc"] == "doc1"
    assert row["content_hash"] == "hash1"
    assert row["properties"] == {"subfolder": "architecture"}
    assert report.nodes_written == 1


def test_write_merges_relationships_grouped_by_dynamic_type_via_bare_endpoint_merges():
    driver = FakeDriver()
    sink = Neo4jSink(driver=driver)
    result = ExtractionResult(
        doc_id="doc1",
        content_hash="hash1",
        relationships=(_relationship("n1", "n2"),),
    )

    report = sink.write("doc1", result)

    queries = driver.session_obj.queries
    assert len(queries) == 1
    cypher, params = queries[0]
    # Endpoints are merged without an entity label so a forward reference to a node
    # not yet written by its own doc doesn't get silently dropped.
    assert "MERGE (src:_Knotlore {id: row.from_id})" in cypher
    assert "MERGE (tgt:_Knotlore {id: row.to_id})" in cypher
    assert "MERGE (src)-[r:DEPENDS_ON]->(tgt)" in cypher
    row = params["rows"][0]
    assert row["from_id"] == "n1"
    assert row["to_id"] == "n2"
    assert row["origin"] == "explicit"
    assert row["rule_id"] is None
    assert row["properties"] == {"alias": "Auth", "context": "depends on Auth"}
    assert report.relationships_written == 1


def test_write_stamps_schema_version_from_kg_schema():
    driver = FakeDriver()
    sink = Neo4jSink(driver=driver)
    result = ExtractionResult(doc_id="doc1", content_hash="hash1", entities=(_entity("n1", "TASK", "Fix bug"),))

    sink.write("doc1", result)

    _, params = driver.session_obj.queries[0]
    assert params["rows"][0]["schema_version"] == _kg.SCHEMA_VERSION


def test_write_groups_multiple_entity_types_into_separate_queries():
    driver = FakeDriver()
    sink = Neo4jSink(driver=driver)
    result = ExtractionResult(
        doc_id="doc1",
        content_hash="hash1",
        entities=(
            _entity("n1", "ARCHITECTURE", "A"),
            _entity("n2", "TASK", "B"),
        ),
    )

    sink.write("doc1", result)

    labels_touched = {cypher for cypher, _ in _batches(driver)}
    assert len(labels_touched) == 2


def test_delete_non_curated_for_doc_excludes_curated_origin():
    driver = FakeDriver()
    sink = Neo4jSink(driver=driver)

    sink.delete_non_curated_for_doc("doc1")

    queries = driver.session_obj.queries
    assert any("origin" in cypher and "curated" in cypher for cypher, _ in queries)
    # Every doc-scoped query binds doc_id.
    doc_scoped = [params for cypher, params in queries if "source_doc" in cypher]
    assert doc_scoped and all(params.get("doc_id") == "doc1" for params in doc_scoped)


def test_delete_non_curated_uses_a_directed_relationship_match():
    # An undirected pattern (`]-()` instead of `]->()`) would match — and
    # delete — every relationship twice in real Neo4j, since every
    # relationship this sink writes is created directed.
    driver = FakeDriver()
    sink = Neo4jSink(driver=driver)

    sink.delete_non_curated_for_doc("doc1")

    rel_query = next(c for c, _ in driver.session_obj.queries if "DELETE r" in c)
    assert "]->()" in rel_query
    assert "]-()" not in rel_query


def test_delete_non_curated_node_query_protects_nodes_with_curated_relationships():
    # A plain DETACH DELETE would cascade onto any origin=curated edge still
    # attached to the node, violating curated immunity (spec §6.2).
    driver = FakeDriver()
    sink = Neo4jSink(driver=driver)

    sink.delete_non_curated_for_doc("doc1")

    node_query = next(c for c, _ in driver.session_obj.queries if "DETACH DELETE n" in c)
    assert "curated" in node_query
    assert "NOT EXISTS" in node_query


def test_relationship_write_does_not_unconditionally_clobber_curated_origin():
    # Real bug (issue #5): re-ingesting a doc whose extraction reproduces a
    # curated edge (same endpoints+type) used to silently SET r.origin back
    # to 'extracted', destroying curated immunity on write, not just on
    # delete (spec §6.2). ON MATCH must be conditioned on the *existing*
    # relationship's origin, and ON CREATE must still set properties
    # unconditionally for a brand-new relationship.
    driver = FakeDriver()
    sink = Neo4jSink(driver=driver)
    result = ExtractionResult(
        doc_id="doc1",
        content_hash="hash1",
        relationships=(_relationship("n1", "n2"),),
    )

    sink.write("doc1", result)

    cypher, _ = driver.session_obj.queries[0]
    assert "ON CREATE SET" in cypher
    assert "ON MATCH" not in cypher or "curated" in cypher
    # The write must gate its property overwrite on whether the pre-existing
    # relationship is already curated -- some conditional construct
    # referencing r.origin has to appear outside of ON CREATE.
    on_create_idx = cypher.index("ON CREATE SET")
    on_create_end = cypher.index("\n\n") if "\n\n" in cypher else len(cypher)
    rest = cypher[on_create_idx:]
    assert "curated" in rest


def test_delete_non_curated_for_doc_returns_a_delete_report():
    driver = FakeDriver()
    sink = Neo4jSink(driver=driver)

    report = sink.delete_non_curated_for_doc("doc1")

    assert report.deleted_count == 0
    assert report.orphans == ()


def test_delete_non_curated_for_doc_counts_deleted_relationships_and_nodes():
    rel_result = FakeResult(record={"c": 2})
    node_result = FakeResult(record={"c": 1})
    driver = FakeDriver(run_results=[FakeResult(), rel_result, FakeResult(), node_result])
    sink = Neo4jSink(driver=driver)

    report = sink.delete_non_curated_for_doc("doc1")

    assert report.deleted_count == 3


def test_delete_non_curated_for_doc_runs_an_orphan_detection_query():
    driver = FakeDriver()
    sink = Neo4jSink(driver=driver)

    sink.delete_non_curated_for_doc("doc1")

    queries = driver.session_obj.queries
    orphan_query = next(cypher for cypher, _ in queries if "elementId" in cypher)
    assert "curated" in orphan_query
    assert "doc1" not in orphan_query  # doc_id travels as a bound param, not inline
    # Spec §6.3: the edge is marked orphaned in the graph, not just reported
    # back through JobResult -- so the Graph page can style it later.
    assert "SET cr.orphaned = true" in orphan_query
    # Must run before the protective node delete, since the delete changes
    # which nodes/edges are still "attached" to doc_id.
    detach_idx = next(i for i, (c, _) in enumerate(queries) if "DETACH DELETE n" in c)
    orphan_idx = next(i for i, (c, _) in enumerate(queries) if "elementId" in c)
    assert orphan_idx < detach_idx


def test_delete_non_curated_for_doc_surfaces_orphan_flags_from_the_query():
    orphan_result = FakeResult(records=[{"edge_id": "4:abc:1"}, {"edge_id": "4:abc:2"}])
    driver = FakeDriver(run_results=[
            FakeResult(),
            FakeResult(record={"c": 0}),
            orphan_result,
            FakeResult(record={"c": 0}),
        ])
    sink = Neo4jSink(driver=driver)

    report = sink.delete_non_curated_for_doc("doc1")

    assert {o.edge_id for o in report.orphans} == {"4:abc:1", "4:abc:2"}
    assert all(o.reason for o in report.orphans)


def test_entity_write_removes_stale_entity_labels_before_setting_the_new_one():
    # Without this, a note reclassified on re-ingestion (subfolder or
    # keyword-signal change) would accumulate both the old and new
    # entity-type labels instead of converging on one.
    driver = FakeDriver()
    sink = Neo4jSink(driver=driver)
    result = ExtractionResult(
        doc_id="doc1", content_hash="hash1", entities=(_entity("n1", "TASK", "Retitled note"),)
    )

    sink.write("doc1", result)

    cypher, _ = driver.session_obj.queries[0]
    assert "REMOVE n:" in cypher
    remove_line = next(line for line in cypher.splitlines() if line.startswith("REMOVE n:"))
    set_line = next(line for line in cypher.splitlines() if line.startswith("SET n:"))
    assert remove_line.index("REMOVE") < cypher.index(set_line)
    # every kg-schema entity type is stripped, not just the ones seen so far
    assert "TASK" in remove_line and "ARCHITECTURE" in remove_line


def _source_file(entity_id: str = "f1"):
    return Entity(
        id=entity_id,
        type="SOURCE_FILE",
        name="src/Foo.cs",
        origin="explicit",
        rule_id=None,
        properties={"code_root": "main", "path": "src/Foo.cs"},
    )


def test_shared_entity_is_written_without_an_owning_document():
    # ADR-0036: a SOURCE_FILE node is shared by every document that links
    # to it, so stamping the last writer's source_doc would let that
    # document's re-ingestion delete it out from under the others.
    driver = FakeDriver()
    sink = Neo4jSink(driver=driver)
    result = ExtractionResult(doc_id="wi:1", content_hash="h1", entities=(_source_file(),))

    sink.write("wi:1", result)

    _, params = driver.session_obj.queries[0]
    row = params["rows"][0]
    assert row["source_doc"] is None
    assert row["content_hash"] is None
    assert row["properties"] == {"code_root": "main", "path": "src/Foo.cs"}


def test_owned_entity_still_carries_its_document_next_to_a_shared_one():
    driver = FakeDriver()
    sink = Neo4jSink(driver=driver)
    issue = Entity(id="i1", type="ISSUE", name="Fix login", origin="explicit")
    result = ExtractionResult(doc_id="wi:1", content_hash="h1", entities=(issue, _source_file()))

    sink.write("wi:1", result)

    rows = {row["id"]: row for _, params in _batches(driver) for row in params["rows"]}
    assert rows["i1"]["source_doc"] == "wi:1"
    assert rows["f1"]["source_doc"] is None


def test_delete_non_curated_for_doc_garbage_collects_unlinked_shared_nodes():
    driver = FakeDriver(
        run_results=[
            FakeResult(record={"ids": ["f1"]}),
            FakeResult(record={"c": 2}),
            FakeResult(),
            FakeResult(record={"c": 1}),
            FakeResult(record={"c": 3}),
        ]
    )
    sink = Neo4jSink(driver=driver)

    report = sink.delete_non_curated_for_doc("wi:1")

    queries = driver.session_obj.queries
    gc_idx, (gc_query, gc_params) = next(
        (i, query)
        for i, query in enumerate(queries)
        if "SOURCE_FILE" in query[0] and "DELETE n" in query[0]
    )
    assert gc_params == {"ids": ["f1"]}
    assert "NOT EXISTS" in gc_query and "DELETE n" in gc_query
    assert "DETACH" not in gc_query  # only nodes with no relationships at all
    # Runs last: only once this doc's edges are gone can a shared node
    # have become unlinked.
    assert gc_idx == len(queries) - 1
    assert report.deleted_count == 6


def test_owned_node_delete_never_matches_a_shared_node():
    driver = FakeDriver()
    sink = Neo4jSink(driver=driver)

    sink.delete_non_curated_for_doc("wi:1")

    detach_query = next(c for c, _ in driver.session_obj.queries if "DETACH DELETE n" in c)
    # Shared nodes carry no source_doc, so the owned-node delete -- keyed on
    # source_doc -- can't reach them.
    assert "{source_doc: $doc_id}" in detach_query


def test_map_properties_are_written_as_sorted_json_on_nodes_and_edges():
    # Neo4j can't store a map property (the docx engine's named_extractions
    # is one); test_neo4j_live.py checks the real database accepts the result.
    driver = FakeDriver()
    entity = Entity(
        id="r1",
        type="REQUIREMENT",
        name="BR01",
        origin="extracted",
        rule_id="row",
        properties={"named_extractions": {"views": ["VW_A"], "fields": []}, "req_id": "BR01"},
    )
    rel = Relationship(
        from_id="r1", to_id="r2", type="RELATES_TO", origin="explicit", properties={"meta": {"b": 1, "a": 2}}
    )
    Neo4jSink(driver=driver).write(
        "d", ExtractionResult(doc_id="d", content_hash="h", entities=(entity,), relationships=(rel,))
    )

    (_, node_params), (_, rel_params) = _batches(driver)
    assert node_params["rows"][0]["properties"] == {
        "named_extractions": '{"fields": [], "views": ["VW_A"]}',
        "req_id": "BR01",
    }
    assert rel_params["rows"][0]["properties"] == {"meta": '{"a": 2, "b": 1}'}


# --- orphans are decided after the rewrite (#95, spec §6.3) ------------------


def test_delete_marks_the_nodes_it_keeps_for_a_curated_edge_as_unbacked():
    driver = FakeDriver()

    Neo4jSink(driver=driver).delete_non_curated_for_doc("doc1")

    orphan_query = next(c for c, _ in driver.session_obj.queries if "SET cr.orphaned = true" in c)
    assert "n.unbacked = true" in orphan_query


def test_writing_a_node_makes_it_backed_again_and_reports_the_flags_it_cleared():
    clear = FakeResult(records=[{"edge_id": "4:abc:1"}, {"edge_id": "4:abc:2"}])
    driver = FakeDriver(run_results=[FakeResult(), clear])
    result = ExtractionResult(
        doc_id="doc1", content_hash="h", entities=(Entity(id="n1", type="NOTE", name="n1", origin="extracted"),)
    )

    report = Neo4jSink(driver=driver).write("doc1", result)

    queries = driver.session_obj.queries
    assert "n.unbacked = null" in queries[0][0]
    clear_query, clear_params = queries[-1]
    assert "REMOVE cr.orphaned" in clear_query
    # Only an edge whose both ends are backed is cleared.
    assert clear_query.count("unbacked IS NULL") == 2
    assert clear_params["ids"] == ["n1"]
    assert report.resolved_orphans == ("4:abc:1", "4:abc:2")
