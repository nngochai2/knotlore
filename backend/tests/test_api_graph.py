"""The Graph API's own rules (#12), with a fake graph store: what is rejected,
and that every correction is logged before the graph is written (spec §6.4).
The Cypher is covered against a real Neo4j in `test_graph_live.py`."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.db.graph_store import DocumentNodes, GraphNode, GraphRelationship, GraphUnavailableError, Overview, Subgraph
from app.jobs.store import HashStore, connect
from app.main import create_app

EDGE = GraphRelationship(
    id="5:db:1", from_id="a", to_id="b", type="USES", origin="extracted", rule_id="cs-1",
    source_doc="doc", properties={},
)


class FakeGraphStore:
    def __init__(self, db_path: str) -> None:
        self.db_path = db_path
        self.edges = {EDGE.id: EDGE}
        # What the corrections table held when each graph write happened.
        self.logged_at_write: list[list[tuple[str, str, str | None]]] = []
        self.overview_limits: list[int] = []
        self.documents: dict[str, DocumentNodes] = {}

    def count_by_document(self, doc_ids: list[str]) -> dict[str, DocumentNodes]:
        return {d: self.documents[d] for d in doc_ids if d in self.documents}

    def _record_write(self) -> None:
        self.logged_at_write.append(corrections(self.db_path))

    def document(self, doc_id: str, limit: int) -> Subgraph | None:
        if doc_id not in self.documents:
            return None
        node = GraphNode(
            id="n", type="REQUIREMENT", name="n", origin="extracted", rule_id=None,
            source_doc=doc_id, properties={},
        )
        return Subgraph(nodes=(node,), relationships=(), truncated=False)

    def node_exists(self, node_id: str) -> bool:
        return node_id in ("a", "b")

    def subgraph(self, center_id: str, depth: int, types: list[str], limit: int) -> Subgraph | None:
        if not self.node_exists(center_id):
            return None
        node = GraphNode(
            id=center_id, type="NOTE", name=center_id, origin="extracted", rule_id=None,
            source_doc="doc", properties={},
        )
        return Subgraph(nodes=(node,), relationships=(), truncated=False)

    def overview(self, limit: int) -> Overview:
        self.overview_limits.append(limit)
        return Overview(nodes=(), relationships=(), truncated=False, total_nodes=0)

    def search(self, query: str, limit: int) -> list[GraphNode]:
        return []

    def relationship(self, relationship_id: str) -> GraphRelationship | None:
        return self.edges.get(relationship_id)

    def find(self, from_id: str, to_id: str, rel_type: str) -> GraphRelationship | None:
        return next(
            (e for e in self.edges.values() if (e.from_id, e.to_id, e.type) == (from_id, to_id, rel_type)),
            None,
        )

    def curate(self, from_id: str, to_id: str, rel_type: str) -> tuple[GraphRelationship, bool]:
        self._record_write()
        existing = self.find(from_id, to_id, rel_type)
        edge = replace(existing or EDGE, from_id=from_id, to_id=to_id, type=rel_type, origin="curated")
        return edge, existing is None

    def retype(self, relationship_id: str, rel_type: str) -> GraphRelationship:
        self._record_write()
        return replace(self.edges[relationship_id], id="5:db:2", type=rel_type, origin="curated")

    def delete(self, relationship_id: str) -> None:
        self._record_write()
        del self.edges[relationship_id]


def corrections(db_path: str) -> list[tuple[str, str, str | None]]:
    rows = connect(db_path).execute(
        "SELECT action, rel_type, originating_rule_id FROM corrections ORDER BY id"
    ).fetchall()
    return [(r[0], r[1], r[2]) for r in rows]


@pytest.fixture
def graph(tmp_path: Path) -> FakeGraphStore:
    return FakeGraphStore(str(tmp_path / "db.sqlite3"))


@pytest.fixture
def client(tmp_path: Path, graph: FakeGraphStore) -> Iterator[TestClient]:
    app = create_app(db_path=graph.db_path, configs_dir=str(tmp_path / "configs"), graph_store=graph)
    with TestClient(app) as client:
        yield client


@pytest.mark.parametrize(
    ("method", "url", "body"),
    [
        ("post", "/api/graph/relationships", {"from_id": "a", "to_id": "b", "type": "LIKES"}),
        ("put", "/api/graph/relationships/5:db:1", {"type": "LIKES"}),
    ],
)
def test_an_unknown_relationship_type_is_rejected(
    client: TestClient, graph: FakeGraphStore, method: str, url: str, body: dict[str, str]
) -> None:
    resp = client.request(method, url, json=body)

    assert resp.status_code == 422
    assert "LIKES" in resp.text
    assert graph.logged_at_write == []
    assert corrections(graph.db_path) == []


def test_a_relationship_needs_both_nodes_to_exist(client: TestClient, graph: FakeGraphStore) -> None:
    resp = client.post("/api/graph/relationships", json={"from_id": "a", "to_id": "zz", "type": "USES"})

    assert resp.status_code == 404
    assert "zz" in resp.json()["detail"]
    assert corrections(graph.db_path) == []


def test_creating_logs_before_the_graph_write(client: TestClient, graph: FakeGraphStore) -> None:
    resp = client.post("/api/graph/relationships", json={"from_id": "b", "to_id": "a", "type": "USES"})

    assert resp.status_code == 200, resp.text
    assert resp.json()["created"] is True
    assert graph.logged_at_write == [[("create", "USES", None)]]


def test_promoting_logs_the_rule_that_made_the_edge(client: TestClient, graph: FakeGraphStore) -> None:
    resp = client.post("/api/graph/relationships", json={"from_id": "a", "to_id": "b", "type": "USES"})

    assert resp.json()["created"] is False
    assert graph.logged_at_write == [[("create", "USES", "cs-1")]]


def test_retyping_logs_the_type_being_corrected(client: TestClient, graph: FakeGraphStore) -> None:
    resp = client.put("/api/graph/relationships/5:db:1", json={"type": "EXTENDS"})

    assert resp.json()["type"] == "EXTENDS"
    assert graph.logged_at_write == [[("retype", "USES", "cs-1")]]


def test_retyping_to_the_same_type_confirms_the_edge(client: TestClient, graph: FakeGraphStore) -> None:
    # Logging a retype here would tombstone the very edge being kept.
    resp = client.put("/api/graph/relationships/5:db:1", json={"type": "USES"})

    assert resp.json()["origin"] == "curated"
    assert graph.logged_at_write == [[("create", "USES", "cs-1")]]


def test_deleting_logs_before_the_graph_write(client: TestClient, graph: FakeGraphStore) -> None:
    resp = client.delete("/api/graph/relationships/5:db:1")

    assert resp.status_code == 204
    assert graph.logged_at_write == [[("delete", "USES", "cs-1")]]


@pytest.mark.parametrize("method", ["put", "delete"])
def test_changing_an_unknown_relationship_is_not_found(
    client: TestClient, graph: FakeGraphStore, method: str
) -> None:
    body = {"json": {"type": "USES"}} if method == "put" else {}

    resp = client.request(method, "/api/graph/relationships/5:db:9", **body)

    assert resp.status_code == 404
    assert corrections(graph.db_path) == []


def test_a_subgraph_of_an_unknown_node_is_not_found(client: TestClient) -> None:
    assert client.get("/api/graph/subgraph", params={"center_id": "zz"}).status_code == 404


@pytest.mark.parametrize(
    "params",
    [{}, {"center_id": "a", "depth": 0}, {"center_id": "a", "depth": 6}, {"center_id": "a", "types": "PERSON"}],
)
def test_bad_subgraph_parameters_are_rejected(client: TestClient, params: dict[str, object]) -> None:
    assert client.get("/api/graph/subgraph", params=params).status_code == 422


def test_the_overview_is_capped_at_500_nodes_by_default(client: TestClient, graph: FakeGraphStore) -> None:
    client.get("/api/graph/overview")
    client.get("/api/graph/overview", params={"limit": 10_000})
    client.get("/api/graph/overview", params={"limit": 7})

    assert graph.overview_limits == [500, 500, 7]


def test_the_overview_cap_comes_from_server_config(tmp_path: Path, graph: FakeGraphStore) -> None:
    app = create_app(
        db_path=graph.db_path,
        configs_dir=str(tmp_path / "configs"),
        graph_store=graph,
        env={"KNOTLORE_PLUGIN_DIRS": "", "KNOTLORE_GRAPH_OVERVIEW_NODES": "40"},
    )
    with TestClient(app) as client:
        client.get("/api/graph/overview")
        client.get("/api/graph/overview", params={"limit": 41})
        client.get("/api/graph/overview", params={"limit": 39})

    assert graph.overview_limits == [40, 40, 39]


@pytest.mark.parametrize("value", ["0", "-5", "many"])
def test_a_bad_overview_cap_stops_the_server_starting(tmp_path: Path, value: str) -> None:
    with pytest.raises(ValueError, match="KNOTLORE_GRAPH_OVERVIEW_NODES"):
        create_app(
            db_path=":memory:",
            configs_dir=str(tmp_path / "configs"),
            env={"KNOTLORE_PLUGIN_DIRS": "", "KNOTLORE_GRAPH_OVERVIEW_NODES": value},
        )


def test_an_overview_limit_below_one_is_rejected(client: TestClient, graph: FakeGraphStore) -> None:
    assert client.get("/api/graph/overview", params={"limit": 0}).status_code == 422
    assert graph.overview_limits == []


def test_an_unreachable_graph_has_no_overview(
    client: TestClient, graph: FakeGraphStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    def down(*args: object) -> None:
        raise GraphUnavailableError("Neo4j is unreachable")

    monkeypatch.setattr(graph, "overview", down)

    assert client.get("/api/graph/overview").status_code == 503


def test_an_unreachable_graph_is_reported_as_unavailable(
    client: TestClient, graph: FakeGraphStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    def down(*args: object) -> None:
        raise GraphUnavailableError("Neo4j is unreachable")

    monkeypatch.setattr(graph, "search", down)

    resp = client.get("/api/graph/search", params={"q": "x"})

    assert resp.status_code == 503
    assert "Neo4j" in resp.json()["detail"]


def test_without_neo4j_settings_the_real_store_answers_unavailable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("NEO4J_URI", "NEO4J_USER", "NEO4J_PASSWORD"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr("app.db.neo4j_client._driver", None)
    app = create_app(db_path=":memory:", configs_dir=str(tmp_path / "configs"))

    with TestClient(app) as client:
        resp = client.get("/api/graph/search", params={"q": "x"})

    assert resp.status_code == 503


def _record(graph: FakeGraphStore, instance_id: str, doc_id: str, label: str | None) -> None:
    HashStore(connect(graph.db_path)).set_hash(instance_id, doc_id, "h", "t", label=label)


def _subgraph_labels(client: TestClient, graph: FakeGraphStore, *edges: GraphRelationship) -> list[str | None]:
    graph.subgraph = lambda *args: Subgraph(nodes=(), relationships=edges, truncated=False)  # type: ignore[method-assign]
    body = client.get("/api/graph/subgraph", params={"center_id": "a"}).json()
    return [r["source_label"] for r in body["relationships"]]


def test_a_relationship_carries_its_source_documents_label(
    client: TestClient, graph: FakeGraphStore
) -> None:
    _record(graph, "i", "doc", "Project/A.md")
    _record(graph, "i", "other", "Project/B.md")

    edges = (EDGE, replace(EDGE, id="5:db:2", source_doc="other"))

    assert _subgraph_labels(client, graph, *edges) == ["Project/A.md", "Project/B.md"]


@pytest.mark.parametrize("recorded", [False, True])
def test_the_label_is_null_when_none_is_recorded(
    client: TestClient, graph: FakeGraphStore, recorded: bool
) -> None:
    if recorded:
        _record(graph, "i", "doc", None)

    assert _subgraph_labels(client, graph, EDGE) == [None]


def test_a_curated_relationship_with_no_source_document_has_no_label(
    client: TestClient, graph: FakeGraphStore
) -> None:
    _record(graph, "i", "doc", "Project/A.md")

    curated = replace(EDGE, origin="curated", source_doc=None)

    assert _subgraph_labels(client, graph, curated) == [None]


def test_one_label_is_returned_when_instances_recorded_different_ones(
    client: TestClient, graph: FakeGraphStore
) -> None:
    """Two folders can share a document id (#105)."""
    _record(graph, "one", "doc", "vault-one/A.md")
    _record(graph, "two", "doc", "vault-two/A.md")

    assert _subgraph_labels(client, graph, EDGE)[0] in ("vault-one/A.md", "vault-two/A.md")


def test_a_written_relationship_carries_the_label_too(
    client: TestClient, graph: FakeGraphStore
) -> None:
    _record(graph, "i", "doc", "Project/A.md")

    created = client.post(
        "/api/graph/relationships", json={"from_id": "a", "to_id": "b", "type": "USES"}
    ).json()
    retyped = client.put("/api/graph/relationships/5:db:1", json={"type": "IMPLEMENTS"}).json()

    assert created["relationship"]["source_label"] == "Project/A.md"
    assert retyped["source_label"] == "Project/A.md"


def test_what_each_document_has_in_the_graph(client: TestClient, graph: FakeGraphStore) -> None:
    graph.documents = {"a": DocumentNodes(requirements=3, nodes=3, type=None)}

    resp = client.get("/api/graph/documents", params={"doc_id": ["a", "gone"]})

    assert resp.json() == {
        "documents": [
            {"doc_id": "a", "requirements": 3, "nodes": 3, "type": None},
            {"doc_id": "gone", "requirements": 0, "nodes": 0, "type": None},
        ]
    }


def test_a_documents_view(client: TestClient, graph: FakeGraphStore) -> None:
    # A query parameter, so any character in an id arrives whole.
    doc_id = "a/b?c#đặc tả"
    graph.documents = {doc_id: DocumentNodes(requirements=1, nodes=1, type=None)}

    resp = client.get("/api/graph/document", params={"doc_id": doc_id})

    assert resp.status_code == 200
    assert resp.json()["nodes"][0]["source_doc"] == doc_id
    assert client.get("/api/graph/document", params={"doc_id": "gone"}).status_code == 404


def test_document_reads_say_when_neo4j_is_down(client: TestClient, graph: FakeGraphStore) -> None:
    def down(*args: object) -> None:
        raise GraphUnavailableError("Neo4j is unavailable: refused")

    graph.count_by_document = down  # type: ignore[method-assign,assignment]

    assert client.get("/api/graph/documents", params={"doc_id": "a"}).status_code == 503
