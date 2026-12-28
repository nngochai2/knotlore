"""Paragraph, card and heading layouts (ADR-0049, #182 part 2): requirements
written as a line that starts with the ID, as a small table each, or as a
heading and what is under it.

Every document here is invented and built in `tmp_path`. The ID lines copy the
shapes seen in real specs, not their text.
"""

from __future__ import annotations

import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from docx import Document as DocxDocument
from docx.document import Document
from docx.enum.style import WD_STYLE_TYPE
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.text.paragraph import Paragraph
from jsonschema import ValidationError

from app.pipeline.rules.schema import rule_file_from_dict, validate_rule_file
from app.pipeline.sources.docx import DocxSourceAdapter
from app.pipeline.types import ExtractionResult

PARAGRAPH: dict[str, Any] = {"kind": "paragraph"}
READS_ON: dict[str, Any] = {"kind": "paragraph", "reads_on": True}
HEADING: dict[str, Any] = {"kind": "heading"}
CARD: dict[str, Any] = {"kind": "card", "id_labels": ["ID", "Requirement ID"], "text_labels": ["Description"]}
TABLE: dict[str, Any] = {"kind": "table", "id_headers": ["ID"], "text_headers": ["Requirement"]}


def _rules(*layouts: dict[str, Any], **top: Any) -> dict[str, Any]:
    raw: dict[str, Any] = {
        "name": "Invented specs",
        "node_label": "REQUIREMENT",
        "id_pattern": r"^(?:BR|FR|REQ)-?\d+$",
        **top,
    }
    if layouts:
        raw["layouts"] = [{"id": f"ly-{i}", "name": f"Layout {i}", **layout} for i, layout in enumerate(layouts, 1)]
    return raw


def _save(tmp_path: Path, build: Callable[[Document], object]) -> Path:
    document = DocxDocument()
    build(document)
    path = tmp_path / "spec.docx"
    document.save(str(path))
    return path


def _lines(*texts: str) -> Callable[[Document], None]:
    def build(document: Document) -> None:
        for text in texts:
            document.add_paragraph(text)

    return build


def _table(document: Document, *rows: list[str]) -> None:
    table = document.add_table(rows=len(rows), cols=max(len(row) for row in rows))
    for i, row in enumerate(rows):
        for j, text in enumerate(row):
            table.cell(i, j).text = text


def _load(path: Path, raw: dict[str, Any]) -> tuple[ExtractionResult, str]:
    adapter = DocxSourceAdapter(rule_file_from_dict(raw))
    [doc] = adapter.discover(str(path.parent))
    loaded = adapter.load(doc)
    return adapter.extract(loaded, None), loaded.content


def _read(path: Path, raw: dict[str, Any]) -> ExtractionResult:
    return _load(path, raw)[0]


def _texts(result: ExtractionResult) -> list[tuple[str, str]]:
    return [(str(e.properties["req_id"]), str(e.properties["body"])) for e in result.entities]


# --- Paragraphs that start with an ID ----------------------------------------


@pytest.mark.parametrize(
    ("line", "text"),
    [
        ("BR-1: The desk shall log it.", "The desk shall log it."),
        ("BR-1 – The desk shall log it.", "The desk shall log it."),
        ("BR-1 — The desk shall log it.", "The desk shall log it."),
        ("BR-1 · The desk shall log it.", "The desk shall log it."),
        ("BR-1  The desk shall log it.", "The desk shall log it."),
        ("BR-1 The desk shall log it.", "The desk shall log it."),
        ("BR-1:\u00a0The desk shall log it.", "The desk shall log it."),
        ("BR-1：The desk shall log it.", "The desk shall log it."),
        ("BR-1\tThe desk shall log it.", "The desk shall log it."),
        ("BR-1.) The desk shall log it.", "The desk shall log it."),
        ("BR-1 (Slot booking): Patients can book.", "(Slot booking): Patients can book."),
        ('BR-1: "Save" keeps the form.', '"Save" keeps the form.'),
        ("BR-1: -5 degrees is the lowest.", "-5 degrees is the lowest."),
        ("BR-1: .NET is used.", ".NET is used."),
        ("• BR-1: The page shall load.", "The page shall load."),
    ],
)
def test_a_line_that_starts_with_an_id_is_a_requirement(tmp_path, line, text):
    path = _save(tmp_path, _lines("Introduction", line))

    assert _texts(_read(path, _rules(PARAGRAPH))) == [("BR-1", text)]


@pytest.mark.parametrize(
    "line",
    ["The rules below build on BR-1.", "BR-1x is a part number.", "(BR-1) is in brackets."],
)
def test_a_line_that_does_not_start_with_an_id_is_not_read(tmp_path, line):
    path = _save(tmp_path, _lines(line))

    result, content = _load(path, _rules(PARAGRAPH))

    assert result.entities == ()
    assert content == line


def test_a_bracketed_id_is_read_when_the_pattern_has_the_brackets(tmp_path):
    path = _save(tmp_path, _lines("[R-6.5-008] The service shall answer.", "[R-6.5-009]\tIt shall log."))
    raw = _rules(PARAGRAPH, id_pattern=r"^\[R-[\d.]+-\d+\]$")

    assert _texts(_read(path, raw)) == [("[R-6.5-008]", "The service shall answer."), ("[R-6.5-009]", "It shall log.")]


def test_the_longest_full_match_is_the_id(tmp_path):
    path = _save(tmp_path, _lines("SRS-AGT-0004 · Agents register once.", "F3.1.2 – Export."))
    raw = _rules(PARAGRAPH, id_pattern=r"^(?:SRS(?:-[A-Z]+)?(?:-\d+)?|F\d+(?:\.\d+)*)$")

    assert _texts(_read(path, raw)) == [("SRS-AGT-0004", "Agents register once."), ("F3.1.2", "Export.")]


def test_the_id_is_written_as_the_layout_says(tmp_path):
    path = _save(tmp_path, _lines("br 7: Charge a fee."))
    raw = _rules(PARAGRAPH, id_pattern=r"^BR\s*(\d+)$", id_format="BR{:02d}", id_flags="IGNORECASE")

    assert _texts(_read(path, raw)) == [("BR07", "Charge a fee.")]


def test_line_breaks_and_tabs_in_the_text_are_kept(tmp_path):
    path = _save(tmp_path, _lines("BR-1 Follow an issue\nA user\tfollows it."))

    [entity] = _read(path, _rules(PARAGRAPH)).entities

    assert entity.properties["body"] == "Follow an issue\nA user\tfollows it."
    assert entity.name == "Follow an issue"
    assert entity.rule_id == "ly-1"


def test_a_list_item_is_a_paragraph(tmp_path):
    path = _save(tmp_path, lambda d: d.add_paragraph("BR-1: Charge a fee.", style="List Bullet"))

    assert _texts(_read(path, _rules(PARAGRAPH))) == [("BR-1", "Charge a fee.")]


def test_an_id_alone_is_a_requirement_with_no_text(tmp_path):
    path = _save(tmp_path, _lines("BR-1"))

    result = _read(path, _rules(PARAGRAPH))

    assert _texts(result) == [("BR-1", "")]
    assert result.entities[0].name == "BR-1"
    assert result.document_warning == "No text for BR-1."


def test_read_paragraphs_are_not_context_and_others_are(tmp_path):
    path = _save(tmp_path, _lines("Introduction", "BR-1: Charge a fee.", "A closing remark."))

    result, content = _load(path, _rules(PARAGRAPH))

    assert content == "Introduction\n\nA closing remark."
    assert _texts(result) == [("BR-1", "Charge a fee.")]


def test_the_later_of_an_index_line_and_the_detail_line_is_kept(tmp_path):
    path = _save(tmp_path, _lines("FR-1 – Booking", "FR-1: A patient can book a slot."))

    assert _texts(_read(path, _rules(PARAGRAPH))) == [("FR-1", "A patient can book a slot.")]


def test_ids_that_restart_in_each_section_are_one_requirement_and_a_warning(tmp_path):
    def build(document: Document) -> None:
        for feature, text in [("Booking", "Book a slot."), ("Billing", "Send a bill.")]:
            document.add_heading(feature, 1)
            document.add_paragraph(f"REQ-1: {text}")

    result = _read(_save(tmp_path, build), _rules(PARAGRAPH))

    assert _texts(result) == [("REQ-1", "Send a bill.")]
    assert result.document_warning == "REQ-1 is written more than once. Only one of each was kept."


def test_a_paragraph_layout_does_not_read_headings(tmp_path):
    path = _save(tmp_path, lambda d: d.add_heading("BR-1 Fees", 2))

    assert _read(path, _rules(PARAGRAPH)).entities == ()


def test_each_paragraph_is_read_by_the_first_layout_that_matches_it(tmp_path):
    path = _save(tmp_path, _lines("BR-1: Charge a fee.", "UC-2: Book a pitch."))
    raw = _rules({**PARAGRAPH, "id_pattern": r"^UC-\d+$"}, PARAGRAPH, {**PARAGRAPH, "id_pattern": r"^[A-Z]+-\d+$"})

    assert [(e.properties["req_id"], e.rule_id) for e in _read(path, raw).entities] == [
        ("BR-1", "ly-2"),
        ("UC-2", "ly-1"),
    ]


def test_without_layouts_no_paragraph_is_read(tmp_path):
    path = _save(tmp_path, _lines("BR-1: Charge a fee."))

    result, content = _load(path, _rules())

    assert result.entities == ()
    assert content == "BR-1: Charge a fee."


# --- Reading on ---------------------------------------------------------------


def test_the_paragraphs_below_are_left_out_unless_the_layout_reads_on(tmp_path):
    path = _save(tmp_path, _lines("FR-1 Follow an issue", "A user follows it.", "", "They get mail."))

    plain, context = _load(path, _rules(PARAGRAPH))
    reading_on, rest = _load(path, _rules(READS_ON))

    assert _texts(plain) == [("FR-1", "Follow an issue")]
    assert context == "A user follows it.\n\nThey get mail."
    assert _texts(reading_on) == [("FR-1", "Follow an issue\nA user follows it.\nThey get mail.")]
    assert reading_on.entities[0].name == "Follow an issue"
    assert rest == ""


def test_reading_on_stops_at_a_heading_of_any_level(tmp_path):
    def build(document: Document) -> None:
        document.add_paragraph("FR-1: Book a slot.")
        document.add_paragraph("A week ahead at most.")
        document.add_heading("Notes", 4)
        document.add_paragraph("Not part of it.")

    result, content = _load(_save(tmp_path, build), _rules(READS_ON))

    assert _texts(result) == [("FR-1", "Book a slot.\nA week ahead at most.")]
    assert content == "Notes\n\nNot part of it."


def test_reading_on_stops_at_the_next_requirement_any_layout_reads(tmp_path):
    def build(document: Document) -> None:
        document.add_paragraph("FR-1: Book a slot.")
        document.add_paragraph("UC-9: Another layout reads this.")
        document.add_paragraph("Under neither.")
        document.add_paragraph("FR-2: Cancel it.")
        _table(document, ["ID", "Requirement"], ["FR-3", "From a table."])
        document.add_paragraph("After the table.")

    raw = _rules(TABLE, READS_ON, {**PARAGRAPH, "id_pattern": r"^UC-\d+$"})
    result, content = _load(_save(tmp_path, build), raw)

    assert _texts(result) == [
        ("FR-1", "Book a slot."),
        ("UC-9", "Another layout reads this."),
        ("FR-2", "Cancel it."),
        ("FR-3", "From a table."),
    ]
    assert content == "Under neither.\n\nAfter the table."


def test_a_table_that_is_not_read_is_not_part_of_the_text_and_stays_context(tmp_path):
    def build(document: Document) -> None:
        document.add_paragraph("FR-1: Book a slot.")
        _table(document, ["Limit", "7 days"])
        document.add_paragraph("Longer for members.")

    result, content = _load(_save(tmp_path, build), _rules(TABLE, READS_ON))

    assert _texts(result) == [("FR-1", "Book a slot.\nLonger for members.")]
    assert content == "Limit  7 days"


def test_a_section_title_without_a_heading_style_is_taken_into_the_text(tmp_path):
    """What ADR-0049 does with real specs that don't use heading styles: only
    a real heading or the next requirement ends reading on."""
    path = _save(tmp_path, _lines("FR-1: Book a slot.", "7.3 Reliability", "FR-2: Recover."))

    assert _texts(_read(path, _rules(READS_ON)))[0] == ("FR-1", "Book a slot.\n7.3 Reliability")


# --- Headings -----------------------------------------------------------------


def _feature(document: Document) -> None:
    document.add_heading("Features", 1)
    document.add_heading("FR-1: Unlock a bike", 2)
    document.add_paragraph("A rider unlocks it with a card.")
    _table(document, ["Limit", "30 minutes"])
    document.add_heading("Errors", 3)
    document.add_paragraph("A broken dock is reported.")
    document.add_heading("Glossary", 2)
    document.add_paragraph("Dock: where a bike stands.")


def test_a_heading_section_runs_to_the_next_heading_of_the_same_or_a_higher_level(tmp_path):
    result, content = _load(_save(tmp_path, _feature), _rules(HEADING))

    assert _texts(result) == [
        ("FR-1", "Unlock a bike\nA rider unlocks it with a card.\nErrors\nA broken dock is reported.")
    ]
    assert result.entities[0].name == "Unlock a bike"
    assert content == "Features\n\nLimit  30 minutes\n\nGlossary\n\nDock: where a bike stands."


def test_a_heading_section_ends_at_the_next_requirement(tmp_path):
    def build(document: Document) -> None:
        document.add_heading("FR-1 Unlock", 1)
        document.add_paragraph("With a card.")
        document.add_heading("FR-2 Lock", 2)
        document.add_paragraph("By pushing it in.")
        document.add_paragraph("BR-3: Charge a fee.")

    result = _read(_save(tmp_path, build), _rules(HEADING, PARAGRAPH))

    assert _texts(result) == [("FR-1", "Unlock\nWith a card."), ("FR-2", "Lock\nBy pushing it in."), ("BR-3", "Charge a fee.")]


def test_a_heading_layout_does_not_read_other_paragraphs(tmp_path):
    path = _save(tmp_path, _lines("FR-1: Unlock a bike"))

    assert _read(path, _rules(HEADING)).entities == ()


def _set_outline_level(element: Any, level: int) -> None:
    properties = element.get_or_add_pPr()
    outline = OxmlElement("w:outlineLvl")
    outline.set(qn("w:val"), str(level))
    properties.append(outline)


def _styled(document: Document, text: str, name: str, base: str | None = None, level: int | None = None) -> Paragraph:
    if name not in [s.name for s in document.styles]:
        style = document.styles.add_style(name, WD_STYLE_TYPE.PARAGRAPH)
        if base is not None:
            style.base_style = document.styles[base]
        if level is not None:
            _set_outline_level(style.element, level)
    return document.add_paragraph(text, style=name)


def test_an_outline_level_from_the_paragraph_or_its_styles_makes_a_heading(tmp_path):
    def build(document: Document) -> None:
        _styled(document, "FR-1 From a style", "Spec title", level=1)
        _styled(document, "FR-2 From a base style", "Spec sub title", base="Spec title")
        _set_outline_level(document.add_paragraph("FR-3 From the paragraph")._p, 1)

    result = _read(_save(tmp_path, build), _rules(HEADING))

    assert [req_id for req_id, _ in _texts(result)] == ["FR-1", "FR-2", "FR-3"]


def test_outline_level_nine_is_body_text(tmp_path):
    def build(document: Document) -> None:
        paragraph = document.add_heading("FR-1 Not a heading", 2)
        _set_outline_level(paragraph._p, 9)
        _styled(document, "FR-2 Nor this", "Plain again", base="Heading 2", level=9)

    path = _save(tmp_path, build)

    assert _read(path, _rules(HEADING)).entities == ()
    assert [req_id for req_id, _ in _texts(_read(path, _rules(PARAGRAPH)))] == ["FR-1", "FR-2"]


def test_table_of_contents_lines_are_not_read(tmp_path):
    def build(document: Document) -> None:
        _styled(document, "FR-1 Unlock a bike\t3", "toc 1")
        _styled(document, "FR-2 Lock it\t4", "TOC Custom", level=0)

    result, content = _load(_save(tmp_path, build), _rules(HEADING, PARAGRAPH))

    assert result.entities == ()
    assert content == "FR-1 Unlock a bike\t3\n\nFR-2 Lock it\t4"


def test_a_file_without_a_usable_styles_part_is_still_read(tmp_path):
    path = _save(tmp_path, _lines("FR-1: Book a slot."))
    with zipfile.ZipFile(path) as source:
        parts = {name: source.read(name) for name in source.namelist()}
    types = parts["[Content_Types].xml"]
    broken = types.replace(b"wordprocessingml.styles+xml", b"unknown+xml")
    assert broken != types
    with zipfile.ZipFile(path, "w") as target:
        for name, data in {**parts, "[Content_Types].xml": broken}.items():
            target.writestr(name, data)

    assert _texts(_read(path, _rules(HEADING, PARAGRAPH))) == [("FR-1", "Book a slot.")]


# --- Cards --------------------------------------------------------------------


def test_a_card_is_one_requirement(tmp_path):
    def build(document: Document) -> None:
        _table(
            document,
            ["ID", "FR-1"],
            ["Name", "Day before"],
            ["Description", "A reminder is sent the day before."],
            ["Priority", "High"],
        )
        document.add_paragraph("")
        _table(document, ["requirement  id", "FR-2", "Owner", "Ann"], ["DESCRIPTION", "It can be turned off.", "", ""])

    result, content = _load(_save(tmp_path, build), _rules(CARD))

    assert _texts(result) == [("FR-1", "A reminder is sent the day before."), ("FR-2", "It can be turned off.")]
    assert [e.rule_id for e in result.entities] == ["ly-1", "ly-1"]
    assert content == ""


@pytest.mark.parametrize(
    "rows",
    [
        [["ID", "FR-1"], ["Name", "No description row"]],
        [["Name", "No ID row"], ["Description", "Text."]],
        [["ID", "TC-1"], ["Description", "An ID of another sort."]],
    ],
)
def test_a_table_without_both_labels_and_an_id_is_not_a_card(tmp_path, rows):
    path = _save(tmp_path, lambda d: _table(d, *rows))

    result, content = _load(path, _rules(CARD))

    assert result.entities == ()
    assert content != ""


def test_the_earliest_label_in_the_list_wins(tmp_path):
    path = _save(tmp_path, lambda d: _table(d, ["ID", "FR-1"], ["Note", "Aside."], ["Statement", "The text."]))

    assert _texts(_read(path, _rules({**CARD, "text_labels": ["Statement", "Note"]}))) == [("FR-1", "The text.")]


def test_a_card_with_an_empty_statement_is_still_a_requirement(tmp_path):
    path = _save(tmp_path, lambda d: _table(d, ["ID", "FR-1"], ["Description", ""]))

    result = _read(path, _rules(CARD))

    assert _texts(result) == [("FR-1", "")]
    assert result.entities[0].name == "FR-1"


def test_a_table_is_read_by_the_first_table_or_card_layout_that_reads_it(tmp_path):
    def build(document: Document) -> None:
        _table(document, ["ID", "Requirement"], ["FR-1", "From a row."], ["Description", "x"])
        document.add_paragraph("")
        _table(document, ["ID", "FR-2"], ["Description", "From a card."])

    path = _save(tmp_path, build)

    for layouts in [(CARD, TABLE), (TABLE, CARD)]:
        assert _texts(_read(path, _rules(*layouts))) == [("FR-1", "From a row."), ("FR-2", "From a card.")]


# --- The schema ---------------------------------------------------------------


def test_every_kind_of_layout_is_valid():
    validate_rule_file(_rules(TABLE, CARD, HEADING, PARAGRAPH, READS_ON))


@pytest.mark.parametrize(
    "layout",
    [
        pytest.param({"kind": "card"}, id="card-without-labels"),
        pytest.param({"kind": "card", "id_labels": ["ID"]}, id="card-without-text-labels"),
        pytest.param({**CARD, "id_labels": []}, id="no-label-names"),
        pytest.param({**HEADING, "id_column": 1}, id="heading-with-a-column"),
        pytest.param({**HEADING, "reads_on": True}, id="heading-that-reads-on"),
        pytest.param({**PARAGRAPH, "text_headers": ["Text"]}, id="paragraph-with-headers"),
        pytest.param({"kind": "sentence"}, id="unknown-kind"),
    ],
)
def test_a_layout_with_the_wrong_settings_cannot_be_saved(layout):
    with pytest.raises(ValidationError):
        validate_rule_file(_rules(layout))


# --- Edges ---------------------------------------------------------------------


def test_an_empty_heading_paragraph_still_ends_a_section_and_reading_on(tmp_path):
    def build(document: Document) -> None:
        document.add_heading("FR-1 Unlock", 1)
        document.add_heading("", 1)
        document.add_paragraph("Another chapter.")
        document.add_paragraph("FR-2: Lock it.")
        document.add_heading("", 3)
        document.add_paragraph("Ordinary text.")

    result, content = _load(_save(tmp_path, build), _rules(HEADING, READS_ON))

    assert _texts(result) == [("FR-1", "Unlock"), ("FR-2", "Lock it.")]
    assert content == "Another chapter.\n\nOrdinary text."


def test_a_line_with_only_an_id_that_takes_more_is_titled_by_its_id(tmp_path):
    def build(document: Document) -> None:
        document.add_heading("FR-1", 1)
        document.add_paragraph("A rider unlocks it.")
        document.add_paragraph("FR-2")
        document.add_paragraph("A rider locks it.")

    result = _read(_save(tmp_path, build), _rules(HEADING, READS_ON))

    assert [(e.name, e.properties["body"]) for e in result.entities] == [
        ("FR-1", "A rider unlocks it."),
        ("FR-2", "A rider locks it."),
    ]


def _without_outline_levels(document: Document) -> None:
    """As some generators save them: heading styles with no `w:outlineLvl`."""
    for outline in document.styles.element.findall(f".//{qn('w:outlineLvl')}"):
        outline.getparent().remove(outline)


def test_built_in_heading_styles_are_headings_without_an_outline_level(tmp_path):
    def build(document: Document) -> None:
        _without_outline_levels(document)
        document.add_heading("FR-1 Unlock", 2)
        document.add_paragraph("With a card.")
        document.add_heading("Errors", 3)
        _styled(document, "FR-2 Lock", "Spec title", base="Heading 2")
        document.add_heading("Glossary", 1)
        document.add_paragraph("FR-3: Charge a fee.")
        document.add_heading("Notes", 4)
        document.add_paragraph("Not part of it.")
        _set_outline_level(document.add_heading("FR-4 Body text", 2)._p, 9)

    result = _read(_save(tmp_path, build), _rules(HEADING, READS_ON))

    assert _texts(result) == [
        ("FR-1", "Unlock\nWith a card.\nErrors"),
        ("FR-2", "Lock"),
        ("FR-3", "Charge a fee."),
        # Level 9 makes it body text, for the paragraph layout.
        ("FR-4", "Body text"),
    ]
    assert [e.rule_id for e in result.entities] == ["ly-1", "ly-1", "ly-2", "ly-2"]


def test_an_outline_level_wins_over_a_heading_style_name(tmp_path):
    def build(document: Document) -> None:
        document.add_heading("FR-1 Unlock", 2)
        _set_outline_level(document.add_heading("Details", 1)._p, 3)
        document.add_paragraph("With a card.")

    assert _texts(_read(_save(tmp_path, build), _rules(HEADING))) == [("FR-1", "Unlock\nDetails\nWith a card.")]
