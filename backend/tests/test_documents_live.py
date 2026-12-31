"""What a source's documents have in a real Neo4j (#211): the counts, the note
types and a document's view, through the API."""

from __future__ import annotations

import shutil
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import create_app

pytestmark = [pytest.mark.neo4j, pytest.mark.usefixtures("live_neo4j")]

FIXTURES_DIR = Path(__file__).parent / "fixtures"
SPEC_NAME = "thanh toán/Đặc tả #1.docx"


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    configs = tmp_path / "configs"
    configs.mkdir()
    shutil.copy(FIXTURES_DIR / "obsidian_config.yml", configs / "vault.yml")
    shutil.copy(FIXTURES_DIR / "br_requirements.yml", configs / "specs.yml")
    with TestClient(create_app(db_path=str(tmp_path / "db.sqlite3"), configs_dir=str(configs))) as client:
        yield client


def ingest(client: TestClient, source_type: str, folder: Path, config: str) -> list[dict]:
    """The source's documents after one run."""
    created = client.post(
        "/api/instances", json={"source_type": source_type, "source_path": str(folder), "sinks": ["neo4j"]}
    )
    instance_id = created.json()["instance_id"]
    job = client.post("/api/jobs", json={"instance_id": instance_id, "config_id": config}).json()
    deadline = time.monotonic() + 30
    while client.get(f"/api/jobs/{job['job_id']}").json()["status"] in ("pending", "running"):
        assert time.monotonic() < deadline
        time.sleep(0.05)
    return client.get(f"/api/instances/{instance_id}/documents").json()["documents"]


def test_a_word_document_counts_its_requirements_and_has_a_view(client: TestClient, tmp_path: Path) -> None:
    folder = tmp_path / "specs"
    (folder / "thanh toán").mkdir(parents=True)
    spec = next((FIXTURES_DIR / "sample_specs").rglob("*.docx"))
    shutil.copy(spec, folder / SPEC_NAME)
    shutil.copy(spec, folder / "copy.docx")

    documents = ingest(client, "docx", folder, "specs")
    ids = {d["label"]: d["doc_id"] for d in documents}
    counts = client.get("/api/graph/documents", params={"doc_id": list(ids.values())}).json()["documents"]

    view = client.get("/api/graph/document", params={"doc_id": ids[SPEC_NAME]}).json()

    # The same IDs in two documents are two nodes each, not shared ones.
    assert counts[0]["requirements"] == counts[1]["requirements"] > 0
    assert [c["type"] for c in counts] == [None, None]
    assert len(view["nodes"]) == counts[0]["nodes"]
    assert {n["source_doc"] for n in view["nodes"]} == {ids[SPEC_NAME]}
    assert view["truncated"] is False


def test_a_note_has_its_type_and_is_its_own_node(client: TestClient, tmp_path: Path) -> None:
    vault = tmp_path / "vault"
    shutil.copytree(FIXTURES_DIR / "vault", vault)

    documents = ingest(client, "obsidian", vault, "vault")
    note = next(d for d in documents if d["label"] == "Project/Architecture/API Gateway.md")
    [counts] = client.get("/api/graph/documents", params={"doc_id": note["doc_id"]}).json()["documents"]
    around = client.get("/api/graph/subgraph", params={"center_id": note["doc_id"]})

    assert (counts["type"], counts["requirements"], counts["nodes"]) == ("ARCHITECTURE", 0, 1)
    assert around.status_code == 200
