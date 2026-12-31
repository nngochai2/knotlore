"""What a folder preview gives the review screen (#184): each layout's
requirements and documents with a few examples, and the IDs that look
missed.

Every document here is invented and built in `tmp_path`.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from docx import Document as DocxDocument
from docx.document import Document
from fastapi.testclient import TestClient

from app.main import create_app
from app.pipeline.registry import SINKS, SOURCES

TABLE: dict[str, Any] = {"id": "ly-table", "name": "Tables", "kind": "table", "id_headers": ["ID"], "text_headers": ["Requirement"]}
LINES: dict[str, Any] = {"id": "ly-lines", "name": "Lines", "kind": "paragraph", "reads_on": True}


def _draft(*layouts: dict[str, Any]) -> dict[str, Any]:
    raw: dict[str, Any] = {
        "name": "Invented specs",
        "node_label": "REQUIREMENT",
        "id_pattern": r"^(?:BR|FR)-\d+$",
        "id_format": "{}",
    }
    if layouts:
        raw["layouts"] = list(layouts)
    return raw


def _table(document: Document, *rows: list[str]) -> None:
    table = document.add_table(rows=len(rows), cols=len(rows[0]))
    for i, row in enumerate(rows):
        for j, text in enumerate(row):
            table.cell(i, j).text = text


def _save(folder: Path, name: str, document: Document) -> None:
    folder.mkdir(exist_ok=True)
    document.save(str(folder / name))


def _preview(tmp_path: Path, folder: Path, draft: dict[str, Any]) -> dict[str, Any]:
    (tmp_path / "configs").mkdir(exist_ok=True)
    app = create_app(
        db_path=":memory:",
        configs_dir=str(tmp_path / "configs"),
        sources=SOURCES,
        sinks=SINKS,
        plugin_dirs=[],
        env={},
    )
    with TestClient(app) as client:
        response = client.post(
            "/api/configs/preview",
            data={"source_type": "docx", "data": json.dumps(draft), "source_path": str(folder)},
        )
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()["folder"]
    return body


def test_each_layout_has_its_counts_and_examples_from_each_document(tmp_path: Path) -> None:
    folder = tmp_path / "specs"
    for name, numbers in (("a.docx", range(1, 5)), ("b.docx", range(5, 7))):
        document = DocxDocument()
        _table(document, ["ID", "Requirement"], *[[f"FR-{n}", f"Widget {n} is listed."] for n in numbers])
        _save(folder, name, document)
    document = DocxDocument()
    document.add_paragraph("BR-1 A widget has a name.")
    _save(folder, "c.docx", document)

    summary = _preview(tmp_path, folder, _draft(TABLE, LINES))

    tables, lines = summary["layouts"]
    assert (tables["id"], tables["requirement_count"], tables["document_count"]) == ("ly-table", 6, 2)
    assert [(e["id"], e["document"]) for e in tables["examples"]][:4] == [
        ("FR-1", "a.docx"),
        ("FR-5", "b.docx"),
        ("FR-2", "a.docx"),
        ("FR-6", "b.docx"),
    ]
    assert tables["examples"][0] == {
        "id": "FR-1",
        "text": "Widget 1 is listed.",
        "words": 4,
        "document": "a.docx",
        "long": False,
    }
    assert (lines["id"], lines["requirement_count"], lines["document_count"]) == ("ly-lines", 1, 1)


def test_an_id_read_twice_is_counted_for_the_layout_that_keeps_it(tmp_path: Path) -> None:
    folder = tmp_path / "specs"
    document = DocxDocument()
    document.add_paragraph("FR-1 A summary of it.")
    _table(document, ["ID", "Requirement"], ["FR-1", "Widgets are listed."])
    _save(folder, "a.docx", document)

    summary = _preview(tmp_path, folder, _draft(TABLE, LINES))

    assert [(x["id"], x["requirement_count"]) for x in summary["layouts"]] == [("ly-table", 1)]


def test_a_config_without_layouts_reports_its_first_column_rule(tmp_path: Path) -> None:
    folder = tmp_path / "specs"
    document = DocxDocument()
    _table(document, ["ID", "Requirement"], ["FR-1", "Widgets are listed."])
    _save(folder, "a.docx", document)

    summary = _preview(tmp_path, folder, _draft())

    assert [(x["id"], x["requirement_count"]) for x in summary["layouts"]] == [("id-pattern-match", 1)]


def test_missed_ids_come_with_their_text_and_place(tmp_path: Path) -> None:
    folder = tmp_path / "specs"
    document = DocxDocument()
    document.add_heading("Search", 1)
    _table(document, ["Ref", "Detail"], ["FR-12", "The system searches widgets."])
    document.add_heading("BR-4 Stock is kept", 2)
    _table(document, ["ID", "Requirement"], ["FR-1", "Widgets are listed."], ["FR-1.2", "Widgets are sorted."])
    _save(folder, "a.docx", document)

    summary = _preview(tmp_path, folder, _draft(TABLE))

    assert summary["missed"] == {
        "total": 2,
        "items": [
            {
                "id": "FR-12",
                "text": "The system searches widgets.",
                "words": 4,
                "document": "a.docx",
                "table": 1,
                "heading": "Search",
                "column": 'column "Ref"',
            },
            {
                "id": "BR-4",
                "text": "Stock is kept",
                "words": 3,
                "document": "a.docx",
                "table": None,
                "heading": "BR-4 Stock is kept",
                "column": None,
            },
        ],
    }
    assert [(m["id"], m["text"], m["table"]) for m in summary["other_form"]["items"]] == [
        ("FR-1.2", "Widgets are sorted.", 2)
    ]


def test_a_very_long_requirement_is_flagged_and_its_text_clipped(tmp_path: Path) -> None:
    folder = tmp_path / "specs"
    document = DocxDocument()
    for n in range(1, 6):
        document.add_paragraph(f"FR-{n} Widgets are listed.")
    document.add_paragraph("word " * 400)
    _save(folder, "a.docx", document)

    [layout] = _preview(tmp_path, folder, _draft(LINES))["layouts"]

    assert layout["long_count"] == 1
    [long] = layout["long"]
    assert (long["id"], long["words"], long["long"]) == ("FR-5", 403, True)
    assert len(long["text"]) <= 301 and long["text"].endswith("…")


def test_examples_and_missed_ids_are_bounded(tmp_path: Path) -> None:
    folder = tmp_path / "specs"
    document = DocxDocument()
    _table(document, ["ID", "Requirement"], *[[f"FR-{n}", "Widgets."] for n in range(1, 41)])
    for n in range(1, 211):
        document.add_paragraph(f"BR-{n} Not read.")
    _save(folder, "a.docx", document)

    summary = _preview(tmp_path, folder, _draft(TABLE))

    [layout] = summary["layouts"]
    assert (layout["requirement_count"], len(layout["examples"])) == (40, 30)
    assert (summary["missed"]["total"], len(summary["missed"]["items"])) == (210, 200)
