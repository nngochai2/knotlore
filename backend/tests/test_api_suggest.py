"""`POST /configs/suggest` and `POST /configs/preview` (#153, ADR-0046).

Suggest reads a sample of the user's folder and returns a draft config with
the evidence for each guess; preview shows what that unsaved draft extracts
from the folder. Neither writes anything: not to the graph, the job database
or the configs directory. A missing or empty folder gets the messages, and
Docker hints, a run gives (#122, #139)."""

from __future__ import annotations

import json
import shutil
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

import pytest
from fastapi.testclient import TestClient

from app.main import create_app, suggest_limits_from_env
from app.pipeline.registry import SINKS, SOURCES
from app.pipeline.suggest.types import Limits

FIXTURES = Path(__file__).parent / "fixtures"

_DOCKER_ENV = {
    "KNOTLORE_IN_CONTAINER": "1",
    "KNOTLORE_SAMPLE_DIR": "/app/sample",
    "KNOTLORE_SOURCES_DIR": "/sources",
    "KNOTLORE_SOURCES_HOST": "./sources",
}


class _UntouchableGraph:
    def __getattr__(self, name: str) -> Any:
        raise AssertionError(f"suggesting must not touch the graph (called {name})")


@contextmanager
def _client(
    configs_dir: Path,
    env: dict[str, str] | None = None,
    db_path: str = ":memory:",
    sinks: dict[str, object] = SINKS,
) -> Iterator[TestClient]:
    app = create_app(
        db_path=db_path,
        configs_dir=str(configs_dir),
        fixtures_dir=str(FIXTURES),
        sources=SOURCES,
        sinks=sinks,  # type: ignore[arg-type]
        plugin_dirs=[],
        env=env or {},
        graph_store=_UntouchableGraph(),  # type: ignore[arg-type]
    )
    with TestClient(app) as client:
        yield client


def _vault(tmp_path: Path, name: str = "vault_reference") -> Path:
    vault = tmp_path / "My Folder"
    shutil.copytree(FIXTURES / "suggest" / name, vault)
    return vault


def _suggest(client: TestClient, source_type: str, path: Path | str) -> Any:
    return client.post("/api/configs/suggest", json={"source_type": source_type, "source_path": str(path)})


def test_suggest_returns_the_golden_draft_with_its_evidence(tmp_path: Path) -> None:
    vault = _vault(tmp_path)
    with _client(tmp_path / "configs") as client:
        resp = _suggest(client, "obsidian", vault)

    assert resp.status_code == 200, resp.text
    body = resp.json()
    golden = json.loads((FIXTURES / "golden" / "suggest_vault_reference.json").read_text(encoding="utf-8"))
    assert json.dumps(body["draft"]) == json.dumps(golden["draft"])
    assert body["suggestions"] == golden["suggestions"]
    assert body["unmapped"] == golden["unmapped"]
    assert (body["sampled"], body["scanned"], body["found"]) == (False, 18, 18)
    assert body["source_type"] == "obsidian"
    # The schema the Rules editor builds its forms from.
    assert body["json_schema"]["title"] == "Knotlore Obsidian source config"


def test_suggest_twice_gives_the_same_bytes(tmp_path: Path) -> None:
    vault = _vault(tmp_path, "vault_typed")
    with _client(tmp_path / "configs") as client:
        first = _suggest(client, "obsidian", vault).content
        second = _suggest(client, "obsidian", vault).content
    assert first == second


def test_suggest_for_a_word_folder(tmp_path: Path) -> None:
    folder = tmp_path / "Specs"
    shutil.copytree(FIXTURES / "sample_specs", folder)
    with _client(tmp_path / "configs") as client:
        resp = _suggest(client, "docx", folder)
    assert resp.status_code == 200, resp.text
    assert resp.json()["draft"]["id_pattern"] == r"^BR[-\s]*(\d+)$"


def test_suggest_is_for_folder_sources_only(tmp_path: Path) -> None:
    with _client(tmp_path / "configs") as client:
        resp = _suggest(client, "azure_devops", tmp_path)
    assert resp.status_code == 422
    assert "obsidian" in resp.text


def test_a_blank_path_is_refused(tmp_path: Path) -> None:
    with _client(tmp_path / "configs") as client:
        resp = _suggest(client, "obsidian", "  ")
    assert resp.status_code == 422


def test_a_missing_folder_says_so(tmp_path: Path) -> None:
    missing = tmp_path / "gone"
    with _client(tmp_path / "configs") as client:
        resp = _suggest(client, "obsidian", missing)
    assert resp.status_code == 422
    detail = resp.json()["detail"]
    assert detail["error_code"] == "source_not_found"
    assert str(missing) in detail["message"]
    assert "Nothing was removed" not in detail["message"]
    assert "Docker" not in detail["message"]


def test_an_empty_folder_says_so(tmp_path: Path) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()
    with _client(tmp_path / "configs") as client:
        resp = _suggest(client, "docx", empty)
    assert resp.status_code == 422
    detail = resp.json()["detail"]
    assert detail["error_code"] == "empty_source"
    assert detail["message"] == f"Found no Word documents in '{empty}' to suggest rules from."


def test_a_file_is_not_a_folder(tmp_path: Path) -> None:
    file = tmp_path / "note.md"
    file.write_text("x", encoding="utf-8")
    with _client(tmp_path / "configs") as client:
        resp = _suggest(client, "obsidian", file)
    assert resp.status_code == 422
    assert resp.json()["detail"]["error_code"] == "source_unavailable"


def test_in_docker_a_missing_folder_names_the_sources_mount(tmp_path: Path) -> None:
    with _client(tmp_path / "configs", env=_DOCKER_ENV) as client:
        resp = _suggest(client, "obsidian", tmp_path / "Vault")
    message = resp.json()["detail"]["message"]
    assert "Knotlore runs in Docker" in message
    assert "/sources/<name>" in message


def test_in_docker_an_empty_folder_asks_whether_it_is_mounted(tmp_path: Path) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()
    with _client(tmp_path / "configs", env=_DOCKER_ENV) as client:
        resp = _suggest(client, "obsidian", empty)
    assert "In Docker, check that the folder is under KNOTLORE_SOURCES" in resp.json()["detail"]["message"]


def test_the_caps_are_server_settings(tmp_path: Path) -> None:
    vault = _vault(tmp_path)
    with _client(tmp_path / "configs", env={"KNOTLORE_SUGGEST_MAX_NOTES": "5"}) as client:
        body = _suggest(client, "obsidian", vault).json()
    assert (body["sampled"], body["scanned"], body["found"]) == (True, 5, 18)


def test_suggest_limits_from_env() -> None:
    assert suggest_limits_from_env({}) == Limits(max_notes=2000, max_docx=50, seconds=10.0)
    assert suggest_limits_from_env(
        {"KNOTLORE_SUGGEST_MAX_NOTES": "10", "KNOTLORE_SUGGEST_MAX_DOCX": "3", "KNOTLORE_SUGGEST_SECONDS": "2.5"}
    ) == Limits(max_notes=10, max_docx=3, seconds=2.5)
    for name, raw in [("KNOTLORE_SUGGEST_MAX_NOTES", "0"), ("KNOTLORE_SUGGEST_MAX_DOCX", "x"), ("KNOTLORE_SUGGEST_SECONDS", "-1")]:
        with pytest.raises(ValueError, match=name):
            suggest_limits_from_env({name: raw})


def _assert_nothing_written(configs: Path, db_path: Path) -> None:
    assert list(configs.iterdir()) == [], "the configs directory must stay empty"
    conn = sqlite3.connect(db_path)
    tables = [row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
    assert tables
    for table in tables:
        if not table.startswith("sqlite_"):
            (count,) = conn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()
            assert count == 0, f"{table} has {count} rows"
    conn.close()


def _boom() -> object:
    raise AssertionError("must never build a real sink")


def test_suggest_and_draft_preview_write_nothing(tmp_path: Path) -> None:
    vault = _vault(tmp_path)
    configs = tmp_path / "configs"
    db_path = tmp_path / "knotlore.sqlite3"
    with _client(configs, db_path=str(db_path), sinks={"neo4j": _boom}) as client:
        draft = _suggest(client, "obsidian", vault).json()["draft"]
        resp = client.post(
            "/api/configs/preview",
            data={"source_type": "obsidian", "data": json.dumps(draft), "source_path": str(vault)},
        )
        assert resp.status_code == 200, resp.text
    _assert_nothing_written(configs, db_path)


def test_draft_preview_shows_what_the_unsaved_draft_reads_in_the_folder(tmp_path: Path) -> None:
    vault = _vault(tmp_path)
    with _client(tmp_path / "configs") as client:
        draft = _suggest(client, "obsidian", vault).json()["draft"]
        resp = client.post(
            "/api/configs/preview",
            data={
                "source_type": "obsidian",
                "data": json.dumps(draft),
                "source_path": str(vault),
                "document": "6 - Main Notes/Caching/Cache Invalidation.md",
            },
        )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["folder"]["document"] == "6 - Main Notes/Caching/Cache Invalidation.md"
    assert "Templates/Note Template.md" not in body["folder"]["documents"]
    assert body["folder"]["entity_counts"] == {"NOTE": 10, "TAG": 5}


def test_draft_preview_validates_the_draft(tmp_path: Path) -> None:
    vault = _vault(tmp_path)
    with _client(tmp_path / "configs") as client:
        resp = client.post(
            "/api/configs/preview",
            data={"source_type": "obsidian", "data": json.dumps({"name": "x"}), "source_path": str(vault)},
        )
        unknown = client.post(
            "/api/configs/preview",
            data={"source_type": "nope", "data": "{}", "source_path": str(vault)},
        )
    assert resp.status_code == 422
    assert resp.json()["detail"]["errors"]
    assert unknown.status_code == 422


def test_draft_preview_of_a_missing_folder_says_so(tmp_path: Path) -> None:
    template = {"name": "x", "include_folders": ["N"], "tags_folder": "T", "main_folder": "N",
                "subfolder_type_map": {}, "type_signals": {}, "rel_keywords": {}}
    with _client(tmp_path / "configs") as client:
        resp = client.post(
            "/api/configs/preview",
            data={"source_type": "obsidian", "data": json.dumps(template), "source_path": str(tmp_path / "gone")},
        )
    assert resp.status_code == 422
    assert resp.json()["detail"]["error_code"] == "source_not_found"
