"""The rows a suggestion carries, so that a layout can be judged before it is
ticked (#184).

Every document here is invented and built in `tmp_path`.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from docx import Document as DocxDocument
from docx.document import Document

from app.pipeline.suggest import as_dict, suggest_config


def _table(document: Document, *rows: list[str]) -> None:
    table = document.add_table(rows=len(rows), cols=len(rows[0]))
    for i, row in enumerate(rows):
        for j, text in enumerate(row):
            table.cell(i, j).text = text


def _layouts(folder: Path, **documents: Document) -> list[dict[str, Any]]:
    for name, document in documents.items():
        document.save(str(folder / f"{name}.docx"))
    result = as_dict(suggest_config("docx", str(folder)))
    return [s for s in result["suggestions"] if s["path"] == ["layouts"]]


def _paragraphs(*lines: str) -> Document:
    document = DocxDocument()
    for line in lines:
        document.add_paragraph(line)
    return document


def test_an_unsure_layout_samples_one_row_of_each_prefix_first(tmp_path: Path) -> None:
    # Full sentences without "shall", under prefixes nobody knows.
    first = _paragraphs(*[f"QA-{n} The kiosk prints a ticket for each visitor." for n in range(1, 5)])
    second = _paragraphs(
        "RW-1 The kiosk keeps a list of the films shown today.",
        "RW-2 The kiosk shows the price of each seat in the room.",
    )

    [layout] = _layouts(tmp_path, a=first, b=second)

    assert layout["applied"] is False
    assert layout["sample_count"] == 6
    assert layout["prefixes"] == ["QA", "RW"]
    assert [s["id"] for s in layout["samples"]] == ["QA01", "RW01", "QA02", "RW02", "QA03"]
    assert layout["samples"][1] == {
        "id": "RW01",
        "text": "The kiosk keeps a list of the films shown today.",
        "words": 10,
        "document": "b.docx",
    }
    assert layout["doubt"] == (
        "`QA` IDs aren't seen under a requirement header; `RW` IDs aren't seen under a requirement header"
    )
    assert layout["likely"] is True


def test_a_prefix_that_names_something_else_comes_last(tmp_path: Path) -> None:
    document = _paragraphs(*[f"UC-{n} A visitor buys a ticket at the kiosk today." for n in range(1, 4)])

    [layout] = _layouts(tmp_path, a=document)

    assert (layout["applied"], layout["likely"]) == (False, False)


def test_a_layout_with_one_id_comes_last(tmp_path: Path) -> None:
    document = DocxDocument()
    _table(document, ["Ref", "Requirement"], ["QA-1", "The kiosk prints a ticket for each visitor."])

    [layout] = _layouts(tmp_path, a=document)

    assert (layout["applied"], layout["likely"], layout["sample_count"]) == (False, False, 1)


def test_a_ticked_layout_has_samples_too(tmp_path: Path) -> None:
    document = DocxDocument()
    _table(document, ["ID", "Requirement"], *[[f"FR-{n}", "The kiosk shall print a ticket."] for n in (1, 2)])

    [layout] = _layouts(tmp_path, a=document)

    assert (layout["applied"], layout["sample_count"], layout["doubt"]) == (True, 2, "")
    assert [s["id"] for s in layout["samples"]] == ["FR01", "FR02"]


def test_unfamiliar_prefixes_are_offered_apart_from_familiar_ones(tmp_path: Path) -> None:
    document = _paragraphs(
        "FR-92 The kiosk keeps a history of every change made today.",
        *[f"QA-{n} The kiosk prints a ticket for each visitor." for n in range(1, 4)],
        *[f"UC-{n} A visitor buys a ticket at the kiosk today." for n in range(1, 3)],
    )

    layouts = _layouts(tmp_path, a=document)

    assert [(s["applied"], s["prefixes"]) for s in layouts] == [(False, ["FR"]), (False, ["QA", "UC"])]
