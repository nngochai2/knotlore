"""Previewing a config against the user's own folder (#152): the Ingest
wizard's step 3 shows what a config would extract from the folder the user
just entered, before anything runs.

`POST /configs/{id}/preview` with `source_path` (and optionally `document`)
discovers the documents there with the config's own adapter and runs the
same dry run a fixture preview does. It writes nothing, and a folder that
is missing or empty gets the same messages, and Docker hints, a run does
(#122, #139)."""

from __future__ import annotations

import json
import shutil
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

import yaml
from docx import Document as DocxDocument
from fastapi.testclient import TestClient

from app.main import create_app
from app.pipeline.registry import SINKS, SOURCES

FIXTURES_DIR = Path(__file__).parent / "fixtures"

_DOCKER_ENV = {
    "KNOTLORE_IN_CONTAINER": "1",
    "KNOTLORE_SAMPLE_DIR": "/app/sample",
    "KNOTLORE_SOURCES_DIR": "/sources",
    "KNOTLORE_SOURCES_HOST": "./sources",
}


@contextmanager
def _client(
    configs_dir: Path,
    env: dict[str, str] | None = None,
    sinks: dict[str, object] = SINKS,
    db_path: str = ":memory:",
) -> Iterator[TestClient]:
    app = create_app(
        db_path=db_path,
        configs_dir=str(configs_dir),
        fixtures_dir=str(FIXTURES_DIR),
        sources=SOURCES,
        sinks=sinks,  # type: ignore[arg-type]
        plugin_dirs=[],
        env=env or {},
    )
    with TestClient(app) as client:
        yield client


def _configs(tmp_path: Path) -> Path:
    configs = tmp_path / "configs"
    configs.mkdir()
    shutil.copy(FIXTURES_DIR / "obsidian_config.yml", configs / "obsidian_config.yml")
    shutil.copy(FIXTURES_DIR / "br_requirements.yml", configs / "br_requirements.yml")
    shutil.copy(FIXTURES_DIR / "azure_devops_config.yml", configs / "azure_devops_config.yml")
    return configs


def _vault(tmp_path: Path) -> Path:
    """The user's vault: a copy of the fixture vault somewhere of their own."""
    vault = tmp_path / "My Vault"
    shutil.copytree(FIXTURES_DIR / "vault", vault)
    return vault


def test_preview_against_a_folder_lists_its_documents_and_previews_one(tmp_path: Path) -> None:
    vault = _vault(tmp_path)
    with _client(_configs(tmp_path)) as client:
        resp = client.post(
            "/api/configs/obsidian_config/preview",
            data={"source_path": str(vault), "document": "Project/Tasks/Fix Login Bug.md"},
        )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    # The same extraction a fixture preview of that note gives: wikilinks
    # resolve across the user's whole vault.
    assert [e["name"] for e in body["entities"]] == ["Fix Login Bug"]
    assert len(body["relationships"]) == 2
    folder = body["folder"]
    assert folder["document"] == "Project/Tasks/Fix Login Bug.md"
    assert "Project/Tasks/Fix Login Bug.md" in folder["documents"]
    assert folder["documents"] == sorted(folder["documents"])
    # Counts by entity type across every document in the folder.
    assert folder["entity_counts"]["TASK"] >= 2
    assert folder["entity_counts"]["TAG"] == 2


def test_preview_against_a_folder_defaults_to_its_first_document(tmp_path: Path) -> None:
    vault = _vault(tmp_path)
    with _client(_configs(tmp_path)) as client:
        resp = client.post("/api/configs/obsidian_config/preview", data={"source_path": str(vault)})

    assert resp.status_code == 200, resp.text
    folder = resp.json()["folder"]
    assert folder["document"] == folder["documents"][0]


def test_preview_against_a_docx_folder(tmp_path: Path) -> None:
    specs = tmp_path / "specs"
    shutil.copytree(FIXTURES_DIR / "docs", specs)
    with _client(_configs(tmp_path)) as client:
        resp = client.post(
            "/api/configs/br_requirements/preview",
            data={"source_path": str(specs), "document": "with_tables.docx"},
        )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert len(body["entities"]) == 2
    assert body["folder"]["entity_counts"]["REQUIREMENT"] >= 2


def test_preview_against_a_folder_previews_unsaved_edits(tmp_path: Path) -> None:
    vault = _vault(tmp_path)
    configs = _configs(tmp_path)
    data = yaml.safe_load((configs / "obsidian_config.yml").read_text())
    # The saved config reads the vault's Tags folder; the edit points elsewhere.
    data["tags_folder"] = "Labels"
    with _client(configs) as client:
        resp = client.post(
            "/api/configs/obsidian_config/preview",
            data={"source_path": str(vault), "data": json.dumps(data)},
        )

    assert resp.status_code == 200, resp.text
    assert "TAG" not in resp.json()["folder"]["entity_counts"]


def test_a_document_not_in_the_folder_is_404(tmp_path: Path) -> None:
    vault = _vault(tmp_path)
    with _client(_configs(tmp_path)) as client:
        resp = client.post(
            "/api/configs/obsidian_config/preview",
            data={"source_path": str(vault), "document": "Nowhere/Missing.md"},
        )

    assert resp.status_code == 404


def test_a_missing_folder_says_so(tmp_path: Path) -> None:
    missing = tmp_path / "gone"
    with _client(_configs(tmp_path)) as client:
        resp = client.post("/api/configs/obsidian_config/preview", data={"source_path": str(missing)})

    assert resp.status_code == 422
    detail = resp.json()["detail"]
    assert detail["error_code"] == "source_not_found"
    assert "Can't read the source folder" in detail["message"]
    assert str(missing) in detail["message"]
    assert "Docker" not in detail["message"]


def test_an_empty_folder_says_so(tmp_path: Path) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()
    with _client(_configs(tmp_path)) as client:
        resp = client.post("/api/configs/obsidian_config/preview", data={"source_path": str(empty)})

    assert resp.status_code == 422
    detail = resp.json()["detail"]
    assert detail["error_code"] == "empty_source"
    assert "Found no documents" in detail["message"]
    assert str(empty) in detail["message"]


def test_a_path_that_is_a_file_is_unavailable(tmp_path: Path) -> None:
    file = tmp_path / "note.md"
    file.write_text("x")
    with _client(_configs(tmp_path)) as client:
        resp = client.post("/api/configs/obsidian_config/preview", data={"source_path": str(file)})

    assert resp.status_code == 422
    detail = resp.json()["detail"]
    assert detail["error_code"] == "source_unavailable"
    assert "is not a folder" in detail["message"]


def test_in_docker_a_missing_folder_names_the_sources_mount(tmp_path: Path) -> None:
    with _client(_configs(tmp_path), env=_DOCKER_ENV) as client:
        # A host path the container can't see.
        resp = client.post(
            "/api/configs/obsidian_config/preview", data={"source_path": str(tmp_path / "Vault")}
        )

    assert resp.status_code == 422
    message = resp.json()["detail"]["message"]
    assert "Knotlore runs in Docker" in message
    assert "KNOTLORE_SOURCES" in message
    assert "/sources/<name>" in message


def test_in_docker_an_empty_folder_asks_whether_it_is_mounted(tmp_path: Path) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()
    with _client(_configs(tmp_path), env=_DOCKER_ENV) as client:
        resp = client.post("/api/configs/obsidian_config/preview", data={"source_path": str(empty)})

    assert resp.status_code == 422
    message = resp.json()["detail"]["message"]
    assert "In Docker, check that the folder is under KNOTLORE_SOURCES" in message


def test_folder_preview_writes_nothing_to_the_graph_or_the_job_database(tmp_path: Path) -> None:
    vault = _vault(tmp_path)
    db_path = tmp_path / "knotlore.sqlite3"

    def _boom() -> object:
        raise AssertionError("a folder preview must never build a real sink")

    with _client(_configs(tmp_path), sinks={"neo4j": _boom}, db_path=str(db_path)) as client:
        resp = client.post("/api/configs/obsidian_config/preview", data={"source_path": str(vault)})
        assert resp.status_code == 200, resp.text

    conn = sqlite3.connect(db_path)
    tables = [row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
    assert tables, "the app should have created its tables"
    for table in tables:
        if table.startswith("sqlite_"):
            continue
        (count,) = conn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()
        assert count == 0, f"{table} has {count} rows after a preview"
    conn.close()


def test_source_path_excludes_a_fixture_or_an_upload(tmp_path: Path) -> None:
    vault = _vault(tmp_path)
    with _client(_configs(tmp_path)) as client:
        both = client.post(
            "/api/configs/obsidian_config/preview",
            data={"source_path": str(vault), "fixture_id": "Project/Tasks/Fix Login Bug.md"},
        )
        document_alone = client.post(
            "/api/configs/obsidian_config/preview", data={"document": "Project/Tasks/Fix Login Bug.md"}
        )

    assert both.status_code == 422
    assert document_alone.status_code == 422


def test_an_azure_devops_config_does_not_preview_against_a_source_path(tmp_path: Path) -> None:
    with _client(_configs(tmp_path)) as client:
        resp = client.post(
            "/api/configs/azure_devops_config/preview",
            data={"source_path": "https://server/collection/project"},
        )

    assert resp.status_code == 422
    assert "folder" in str(resp.json()["detail"]).lower()


def test_a_fixture_preview_has_no_folder_summary(tmp_path: Path) -> None:
    with _client(_configs(tmp_path)) as client:
        resp = client.post(
            "/api/configs/br_requirements/preview", data={"fixture_id": "with_tables.docx"}
        )

    assert resp.status_code == 200
    assert resp.json()["folder"] is None


def _spec(path: Path, *tables: list[list[str]]) -> None:
    document = DocxDocument()
    for rows in tables:
        table = document.add_table(rows=len(rows), cols=len(rows[0]))
        for i, row in enumerate(rows):
            for j, text in enumerate(row):
                table.cell(i, j).text = text
    document.save(str(path))


_LAYOUT_RULES = {
    "name": "Invented specs",
    "node_label": "REQUIREMENT",
    "id_pattern": r"^BR-\d+$",
    "layouts": [
        {"id": "ly-1", "name": "Tables", "kind": "table", "id_headers": ["ID"], "text_headers": ["Requirement"]}
    ],
}


def test_preview_gives_each_documents_warnings_and_its_tables_to_check(tmp_path: Path) -> None:
    specs = tmp_path / "specs"
    specs.mkdir()
    _spec(specs / "a.docx", [["ID", "Requirement"], ["BR-1", "Book."]])
    _spec(specs / "b.docx", [["ID", "Requirement"], ["BR-2", ""]], [["Ref", "Part"], ["PN-1", "Bolt"]])
    with _client(_configs(tmp_path)) as client:
        resp = client.post(
            "/api/configs/br_requirements/preview",
            data={"source_path": str(specs), "document": "a.docx", "data": json.dumps(_LAYOUT_RULES)},
        )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert (body["warnings"], body["unread_tables"]) == ([], [])
    assert body["folder"]["documents_to_check"] == [
        {
            "document": "b.docx",
            "warnings": ["No text for BR-2."],
            "unread_tables": [
                {
                    "position": 2, "heading": "", "column": 'column "Ref"', "ids": ["PN-1"], "id_count": 1,
                    "headers": ["Ref", "Part"],
                }
            ],
        }
    ]


def test_preview_of_an_upload_gives_its_warnings(tmp_path: Path) -> None:
    _spec(tmp_path / "a.docx", [["ID", "Requirement"], ["BR1", ""]])
    with _client(_configs(tmp_path)) as client:
        resp = client.post(
            "/api/configs/br_requirements/preview",
            files={"sample": ("a.docx", (tmp_path / "a.docx").read_bytes())},
        )

    assert resp.status_code == 200, resp.text
    assert resp.json()["warnings"] == ["No text for BR01."]
    assert resp.json()["folder"] is None
