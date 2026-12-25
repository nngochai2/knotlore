"""The Graph API against a real Neo4j (#12): the Cypher, and the Phase 4 gate
that human corrections survive re-ingestion (spec §6.2, §6.4; ADR-0010,
ADR-0011). Jobs run through the app's own runner and the real sink."""

from __future__ import annotations

import shutil
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.db.neo4j_client import get_driver
from app.main import create_app

pytestmark = [pytest.mark.neo4j, pytest.mark.usefixtures("live_neo4j")]

FIXTURES_DIR = Path(__file__).parent / "fixtures"
GATEWAY = "Project/Architecture/API Gateway.md"


class Project:
    """A copy of the sample vault, ingested into the graph through the API."""

    def __init__(self, client: TestClient, vault: Path) -> None:
        self.client = client
        self.vault = vault
        created = client.post(
            "/api/instances",
            json={"source_type": "obsidian", "source_path": str(vault), "sinks": ["neo4j"]},
        )
        assert created.status_code == 201, created.text
        self.instance_id = created.json()["instance_id"]

    def ingest(self) -> dict[str, Any]:
        job_id = self.client.post(
            "/api/jobs", json={"instance_id": self.instance_id, "config_id": "vault"}
        ).json()["job_id"]
        deadline = time.monotonic() + 30
        while True:
            job: dict[str, Any] = self.client.get(f"/api/jobs/{job_id}").json()
            if job["status"] not in ("pending", "running"):
                assert job["status"] == "completed", job
                return job
            assert time.monotonic() < deadline, job
            time.sleep(0.05)

    def orphaned(self, center: str) -> list[tuple[str, str, str]]:
        return sorted(k for k, edge in self.edges(center).items() if edge["properties"].get("orphaned"))

    def reingest_the_gateway_note(self) -> None:
        """Change the note, so its next run cleans up and rewrites it."""
        note = self.vault / GATEWAY
        note.write_text(note.read_text(encoding="utf-8") + "\nEdited.\n", encoding="utf-8")
        assert [d["outcome"] for d in self.ingest()["doc_statuses"]].count("updated") == 1

    def node(self, name: str) -> str:
        hits = self.client.get("/api/graph/search", params={"q": name}).json()["nodes"]
        return next(str(n["id"]) for n in hits if n["name"] == name)

    def edges(self, center: str) -> dict[tuple[str, str, str], dict[str, Any]]:
        """The edges one hop around `center`, keyed by endpoint names and type."""
        body = self.client.get("/api/graph/subgraph", params={"center_id": self.node(center)}).json()
        names = {n["id"]: n["name"] for n in body["nodes"]}
        return {(names[r["from_id"]], r["type"], names[r["to_id"]]): r for r in body["relationships"]}


@pytest.fixture
def project(tmp_path: Path) -> Iterator[Project]:
    vault = tmp_path / "vault"
    shutil.copytree(FIXTURES_DIR / "vault", vault)
    configs = tmp_path / "configs"
    configs.mkdir()
    shutil.copy(FIXTURES_DIR / "obsidian_config.yml", configs / "vault.yml")
    app = create_app(db_path=str(tmp_path / "db.sqlite3"), configs_dir=str(configs))
    with TestClient(app) as client:
        project = Project(client, vault)
        project.ingest()
        yield project


EXTRACTED = ("API Gateway", "CONNECTS_TO", "Auth Service")


def test_a_subgraph_holds_the_neighbourhood_of_its_center(project: Project) -> None:
    body = project.client.get(
        "/api/graph/subgraph", params={"center_id": project.node("API Gateway")}
    ).json()

    assert body["truncated"] is False
    by_name = {n["name"]: n for n in body["nodes"]}
    assert {"API Gateway", "Auth Service", "User Database"} <= set(by_name)
    assert by_name["API Gateway"]["type"] == "ARCHITECTURE"
    assert by_name["API Gateway"]["origin"] == "extracted"
    assert by_name["API Gateway"]["source_doc"]
    edge = project.edges("API Gateway")[EXTRACTED]
    assert edge["origin"] == "explicit" and edge["source_doc"] and edge["rule_id"] is None
    assert edge["properties"]["alias"] == "Auth Service"


def test_a_deeper_subgraph_reaches_further(project: Project) -> None:
    center = project.node("User Database")

    def names(depth: int) -> set[str]:
        body = project.client.get(
            "/api/graph/subgraph", params={"center_id": center, "depth": depth}
        ).json()
        return {n["name"] for n in body["nodes"]}

    assert names(1) < names(2)


def test_types_limit_the_neighbours_but_keep_the_center(project: Project) -> None:
    body = project.client.get(
        "/api/graph/subgraph",
        params={"center_id": project.node("API Gateway"), "depth": 2, "types": ["TASK"]},
    ).json()

    assert {n["type"] for n in body["nodes"] if n["name"] != "API Gateway"} <= {"TASK"}
    assert "API Gateway" in {n["name"] for n in body["nodes"]}


def test_a_subgraph_stops_at_the_node_cap_and_says_so(project: Project) -> None:
    center = project.node("API Gateway")
    with get_driver().session() as session:
        session.run(
            "MATCH (c {id: $id}) UNWIND range(1, 320) AS i "
            "CREATE (c)-[:LINKS_TO {origin: 'explicit'}]->(:NOTE {id: 'extra' + i, name: 'extra' + i})",
            id=center,
        ).consume()

    body = project.client.get("/api/graph/subgraph", params={"center_id": center}).json()

    assert body["truncated"] is True
    assert len(body["nodes"]) == 300
    ids = {n["id"] for n in body["nodes"]}
    assert center in ids
    assert all(r["from_id"] in ids and r["to_id"] in ids for r in body["relationships"])


def test_search_matches_names_without_regard_to_case(project: Project) -> None:
    hits = project.client.get("/api/graph/search", params={"q": "gatew"}).json()["nodes"]

    assert [n["name"] for n in hits] == ["API Gateway"]


def test_creating_a_relationship_twice_keeps_one_curated_edge(project: Project) -> None:
    body = {
        "from_id": project.node("Auth Service"),
        "to_id": project.node("User Database"),
        "type": "DEPENDS_ON",
    }

    first = project.client.post("/api/graph/relationships", json=body).json()
    second = project.client.post("/api/graph/relationships", json=body).json()

    assert (first["created"], second["created"]) == (True, False)
    assert first["relationship"]["id"] == second["relationship"]["id"]
    assert first["relationship"]["origin"] == "curated"
    assert first["relationship"]["source_doc"] is None
    matching = [k for k in project.edges("Auth Service") if k == ("Auth Service", "DEPENDS_ON", "User Database")]
    assert len(matching) == 1


def test_a_curated_edge_over_an_extracted_one_promotes_it_and_survives(project: Project) -> None:
    before = project.edges("API Gateway")[EXTRACTED]

    created = project.client.post(
        "/api/graph/relationships",
        json={"from_id": before["from_id"], "to_id": before["to_id"], "type": "CONNECTS_TO"},
    ).json()
    project.reingest_the_gateway_note()

    after = project.edges("API Gateway")[EXTRACTED]
    assert created["created"] is False
    assert after["id"] == before["id"] == created["relationship"]["id"]
    assert after["origin"] == "curated"
    assert after["source_doc"] is None


def test_a_deleted_extracted_edge_stays_deleted_after_re_ingestion(project: Project) -> None:
    edge = project.edges("API Gateway")[EXTRACTED]

    assert project.client.delete(f"/api/graph/relationships/{edge['id']}").status_code == 204
    project.reingest_the_gateway_note()

    edges = project.edges("API Gateway")
    assert EXTRACTED not in edges
    # Only that edge: the note's other link is written as before.
    assert ("API Gateway", "CONNECTS_TO", "User Database") in edges


def test_creating_a_deleted_edge_again_brings_it_back_for_good(project: Project) -> None:
    edge = project.edges("API Gateway")[EXTRACTED]
    project.client.delete(f"/api/graph/relationships/{edge['id']}")

    created = project.client.post(
        "/api/graph/relationships",
        json={"from_id": edge["from_id"], "to_id": edge["to_id"], "type": "CONNECTS_TO"},
    ).json()
    project.reingest_the_gateway_note()

    assert created["created"] is True
    assert project.edges("API Gateway")[EXTRACTED]["origin"] == "curated"


def test_retyping_replaces_the_edge_and_the_old_type_stays_gone(project: Project) -> None:
    edge = project.edges("API Gateway")[EXTRACTED]

    resp = project.client.put(f"/api/graph/relationships/{edge['id']}", json={"type": "DEPENDS_ON"})
    project.reingest_the_gateway_note()

    assert resp.status_code == 200, resp.text
    assert resp.json()["origin"] == "curated"
    assert resp.json()["id"] != edge["id"]
    assert resp.json()["properties"]["alias"] == "Auth Service"
    edges = project.edges("API Gateway")
    assert EXTRACTED not in edges
    assert edges[("API Gateway", "DEPENDS_ON", "Auth Service")]["id"] == resp.json()["id"]


def test_an_unknown_relationship_is_not_found(project: Project) -> None:
    assert project.client.delete("/api/graph/relationships/5:nope:1").status_code == 404


# --- orphans (#95, spec §6.3) ---------------------------------------------------

AUTH = "Project/Architecture/Auth Service.md"


def _curate(project: Project, edge: tuple[str, str, str]) -> dict[str, Any]:
    found = project.edges(edge[0])[edge]
    created = project.client.post(
        "/api/graph/relationships",
        json={"from_id": found["from_id"], "to_id": found["to_id"], "type": edge[1]},
    )
    assert created.status_code == 200, created.text
    return found


def test_a_curated_edge_is_not_orphaned_when_its_note_is_rewritten(project: Project) -> None:
    _curate(project, EXTRACTED)

    project.reingest_the_gateway_note()

    assert project.orphaned("API Gateway") == []


def test_a_curated_edge_is_orphaned_when_its_endpoint_note_is_gone(project: Project) -> None:
    edge = _curate(project, EXTRACTED)
    (project.vault / AUTH).unlink()

    job = project.ingest()

    assert project.orphaned("API Gateway") == [EXTRACTED]
    assert [o["edge_id"] for o in job["orphans"]] == [edge["id"]]


def test_the_flag_clears_once_the_endpoint_note_is_back(project: Project) -> None:
    note = project.vault / AUTH
    original = note.read_text(encoding="utf-8")
    _curate(project, EXTRACTED)
    note.unlink()
    project.ingest()

    note.write_text(original, encoding="utf-8")
    job = project.ingest()

    assert project.orphaned("API Gateway") == []
    assert job["orphans"] == []


def test_a_flag_set_before_the_fix_clears_when_an_endpoint_is_rewritten(project: Project) -> None:
    # What v0.1.0 left behind: the flag, and no marker on the nodes.
    edge = _curate(project, EXTRACTED)
    with get_driver().session() as session:
        session.run(
            "MATCH ()-[r]->() WHERE elementId(r) = $id SET r.orphaned = true", id=edge["id"]
        ).consume()
    assert project.orphaned("API Gateway") == [EXTRACTED]

    project.reingest_the_gateway_note()

    assert project.orphaned("API Gateway") == []


# --- the overview (#142) ----------------------------------------------------------


@pytest.fixture
def bare(tmp_path: Path) -> Iterator[TestClient]:
    """The API over an empty graph, with an overview cap of 3 nodes."""
    app = create_app(
        db_path=str(tmp_path / "db.sqlite3"),
        configs_dir=str(tmp_path / "configs"),
        env={"KNOTLORE_PLUGIN_DIRS": "", "KNOTLORE_GRAPH_OVERVIEW_NODES": "3"},
    )
    with TestClient(app) as client:
        yield client


def _seed_by_degree() -> None:
    """`hub` has 4 relationships, `mid` 3, `low` 2, and the three leaves 1."""
    with get_driver().session() as session:
        session.run(
            "CREATE (hub:NOTE {id: 'hub', name: 'Hub', origin: 'extracted', source_doc: 'doc-hub'}), "
            "(mid:NOTE {id: 'mid', name: 'Mid'}), (low:TASK {id: 'low', name: 'Low'}), "
            "(l1:NOTE {id: 'l1', name: 'L1'}), (l2:NOTE {id: 'l2', name: 'L2'}), "
            "(l3:NOTE {id: 'l3', name: 'L3'}), "
            "(hub)-[:LINKS_TO {origin: 'explicit', source_doc: 'doc-hub'}]->(mid), "
            "(hub)-[:LINKS_TO {origin: 'explicit'}]->(low), "
            "(hub)-[:LINKS_TO {origin: 'explicit'}]->(l1), "
            "(l2)-[:LINKS_TO {origin: 'curated'}]->(hub), "
            "(mid)-[:LINKS_TO {origin: 'explicit'}]->(low), "
            "(mid)-[:LINKS_TO {origin: 'explicit'}]->(l3)"
        ).consume()


def test_the_overview_of_an_empty_graph_is_empty(bare: TestClient) -> None:
    body = bare.get("/api/graph/overview").json()

    assert body == {"nodes": [], "relationships": [], "truncated": False, "total_nodes": 0}


def test_the_overview_keeps_the_most_connected_nodes_and_says_it_was_cut(bare: TestClient) -> None:
    _seed_by_degree()

    body = bare.get("/api/graph/overview", params={"limit": 2}).json()

    assert sorted(n["id"] for n in body["nodes"]) == ["hub", "mid"]
    assert body["truncated"] is True
    assert body["total_nodes"] == 6
    # Only the relationships between the nodes it kept.
    assert [(r["from_id"], r["to_id"]) for r in body["relationships"]] == [("hub", "mid")]


def test_the_overview_stops_at_the_configured_cap(bare: TestClient) -> None:
    _seed_by_degree()

    default = bare.get("/api/graph/overview").json()
    asked_for_more = bare.get("/api/graph/overview", params={"limit": 50}).json()

    for body in (default, asked_for_more):
        assert sorted(n["id"] for n in body["nodes"]) == ["hub", "low", "mid"]
        assert body["truncated"] is True
        assert len(body["relationships"]) == 3


def test_an_overview_that_fits_is_not_truncated(bare: TestClient) -> None:
    _seed_by_degree()
    with get_driver().session() as session:
        session.run("MATCH (n) WHERE n.id IN ['l1', 'l2', 'l3'] DETACH DELETE n").consume()

    body = bare.get("/api/graph/overview").json()

    assert body["truncated"] is False
    assert body["total_nodes"] == 3
    assert len(body["nodes"]) == 3


def test_the_overview_carries_provenance(bare: TestClient) -> None:
    _seed_by_degree()

    body = bare.get("/api/graph/overview", params={"limit": 2}).json()

    hub = next(n for n in body["nodes"] if n["id"] == "hub")
    assert (hub["type"], hub["name"], hub["origin"], hub["source_doc"]) == ("NOTE", "Hub", "extracted", "doc-hub")
    edge = body["relationships"][0]
    assert (edge["type"], edge["origin"], edge["source_doc"]) == ("LINKS_TO", "explicit", "doc-hub")
    assert edge["id"] and "source_label" in edge


def test_the_overview_of_the_sample_vault_holds_all_of_it(project: Project) -> None:
    body = project.client.get("/api/graph/overview").json()
    with get_driver().session() as session:
        nodes = session.run("MATCH (n) WHERE n.id IS NOT NULL RETURN count(n) AS c").single()["c"]
        edges = session.run("MATCH ()-[r]->() RETURN count(r) AS c").single()["c"]

    assert body["truncated"] is False
    assert len(body["nodes"]) == body["total_nodes"] == nodes
    assert len(body["relationships"]) == edges
