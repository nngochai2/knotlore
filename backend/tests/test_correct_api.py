"""The correct-by-example endpoints (#184). Every document is invented."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from docx import Document
from fastapi.testclient import TestClient

from app.main import create_app

RULES: dict[str, Any] = {
    "name": "Invented",
    "node_label": "REQUIREMENT",
    "id_pattern": r"^FR[-\s]*(\d+)$",
    "id_format": "FR{:02d}",
    "layouts": [{"id": "ly-a", "name": "a", "kind": "table", "id_headers": ["ID"], "text_headers": ["Requirement"]}],
}


def _docx(path: Path, *tables: list[list[str]]) -> None:
    document = Document()
    for rows in tables:
        table = document.add_table(rows=len(rows), cols=len(rows[0]))
        for r, row in enumerate(rows):
            for c, value in enumerate(row):
                table.cell(r, c).text = value
        document.add_paragraph("")
    document.save(str(path))


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    _docx(
        tmp_path / "widgets.docx",
        [["ID", "Requirement", "Title"], ["FR-1", "Must", "Widgets are listed."]],
        [["Code", "Name"], ["FE-1", "Kiosk widgets"]],
    )
    return tmp_path


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    return TestClient(create_app(configs_dir=str(tmp_path / "configs"), db_path=str(tmp_path / "db.sqlite3")))


def _post(client: TestClient, path: str, folder: Path, **body: Any) -> Any:
    return client.post(f"/api/configs/{path}", json={"source_path": str(folder), "data": RULES, "document": "widgets.docx", **body})


def test_a_table_is_shown_with_the_cells_it_is_read_from(client: TestClient, folder: Path) -> None:
    body = _post(client, "correct/table", folder, req_id="FR01").json()

    assert (body["table"], body["layout_id"], body["kind"]) == (1, "ly-a", "table")
    assert (body["id_cell"], body["text_cell"]) == ({"row": 1, "column": 0}, {"row": 1, "column": 1})
    assert [c["text"] for c in body["rows"][0]["cells"]] == ["ID", "Requirement", "Title"]


def test_a_correction_returns_the_rules_and_what_changes_and_writes_nothing(client: TestClient, folder: Path) -> None:
    before = sorted(p.name for p in folder.iterdir())

    body = _post(client, "correct", folder, table=1, text_cell={"row": 1, "column": 2}).json()

    assert body["data"]["layouts"][0]["text_headers"] == ["Title", "Requirement"]
    assert body["changes"]["changed_count"] == 1
    assert body["changes"]["changed"][0]["after"]["text"] == "Widgets are listed."
    assert body["reads"][0]["id"] == "FR01"
    assert sorted(p.name for p in folder.iterdir()) == before


def test_an_unread_table_becomes_a_layout(client: TestClient, folder: Path) -> None:
    body = _post(client, "correct", folder, table=2, id_cell={"row": 1, "column": 0}, text_cell={"row": 1, "column": 1}).json()

    assert len(body["data"]["layouts"]) == 2
    assert (body["changes"]["gained_count"], body["changes"]["lost_count"]) == (1, 0)


def test_an_unread_row_starts_from_guessed_cells(client: TestClient, folder: Path) -> None:
    body = _post(client, "correct/table", folder, table=2, req_id="FE-001").json()

    assert body["layout_id"] is None
    assert (body["id_guess"], body["text_guess"]) == ({"row": 1, "column": 0}, {"row": 1, "column": 1})


def test_a_pick_that_cant_be_made_says_why(client: TestClient, folder: Path) -> None:
    response = _post(client, "correct", folder, table=1, text_cell={"row": 1, "column": 0})

    assert response.status_code == 422
    assert response.json()["detail"] == {"error_code": "pick_refused", "message": "The ID and the text can't be the same cell."}


def _pattern_for(client: TestClient, *examples: str) -> Any:
    return client.post("/api/configs/id-pattern", json={"data": RULES, "layout_id": "ly-a", "examples": list(examples)})


def test_example_ids_give_a_pattern_and_say_how_writing_changes(client: TestClient) -> None:
    body = _pattern_for(client, "FR-7", "BR-12").json()

    assert body["examples"] == [
        {"example": "FR-7", "before": "FR07", "after": "FR07"},
        {"example": "BR-12", "before": None, "after": "BR12"},
    ]
    assert body["id_format"] == "{prefix}{number:02d}"


def test_something_that_is_no_id_is_refused(client: TestClient) -> None:
    response = _pattern_for(client, "FR-7", "Login")

    assert response.status_code == 422
    assert "doesn't look like an ID" in response.json()["detail"]["message"]


@pytest.mark.parametrize("example", ["Req-1", "req-1"])
def test_mixed_or_lower_case_ids_ignore_case_on_a_layout_without_flags(client: TestClient, example: str) -> None:
    data = {**RULES, "id_flags": ""}

    body = client.post("/api/configs/id-pattern", json={"data": data, "layout_id": "ly-a", "examples": [example]}).json()

    assert body["id_flags"] == "IGNORECASE"
    assert body["examples"][0]["after"] == "REQ01"


@pytest.mark.parametrize(
    ("id_format", "pattern", "said"),
    [
        ("FR{:02d}", "^FR(\\d+", "can be read"),
        ("FR{:02d}", "^FR\\d+$", "brackets around the number"),
        ("{prefix}{number:02d}", "^(FR|BR)(\\d+)$", "(?P<prefix>...) and (?P<number>...)"),
    ],
)
def test_a_typed_pattern_a_run_would_fail_on_is_refused(
    client: TestClient, id_format: str, pattern: str, said: str
) -> None:
    data = {**RULES, "id_format": id_format}

    response = client.post("/api/configs/id-pattern/check", json={"data": data, "layout_id": "ly-a", "pattern": pattern})

    assert response.status_code == 422
    assert said in response.json()["detail"]["message"]


def test_a_typed_pattern_a_run_can_use_passes(client: TestClient) -> None:
    body = {"data": RULES, "layout_id": "ly-a", "pattern": "^FR-(\\d+)$"}

    assert client.post("/api/configs/id-pattern/check", json=body).json() == {"ok": True}

