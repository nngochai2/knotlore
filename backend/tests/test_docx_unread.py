"""What wasn't read (ADR-0049 section 6, #182 part 3): the document warnings,
and the ID-shaped tables a preview lists.

Every document here is invented and built in `tmp_path`.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from docx import Document as DocxDocument
from docx.document import Document

from app.pipeline.rules.schema import rule_file_from_dict
from app.pipeline.sources.docx import DocxSourceAdapter
from app.pipeline.types import ExtractionResult, UnreadTable

PARAGRAPH: dict[str, Any] = {"kind": "paragraph"}
READS_ON: dict[str, Any] = {"kind": "paragraph", "reads_on": True}
HEADING: dict[str, Any] = {"kind": "heading"}
CARD: dict[str, Any] = {"kind": "card", "id_labels": ["ID"], "text_labels": ["Description"]}
TABLE: dict[str, Any] = {"kind": "table", "id_headers": ["ID"], "text_headers": ["Requirement"]}
BY_ID_ONLY: dict[str, Any] = {"kind": "table", "id_headers": ["ID"]}


def _rules(*layouts: dict[str, Any], **top: Any) -> dict[str, Any]:
    raw: dict[str, Any] = {
        "name": "Invented specs",
        "node_label": "REQUIREMENT",
        "id_pattern": r"^(?:BR|FR)[-_ ]?(\d+)$",
        "id_format": "FR-{}",
        **top,
    }
    if layouts:
        raw["layouts"] = [{"id": f"ly-{i}", "name": f"Layout {i}", **layout} for i, layout in enumerate(layouts, 1)]
    return raw


def _plain(*layouts: dict[str, Any], **top: Any) -> dict[str, Any]:
    """Rules whose ids are written as found."""
    return _rules(*layouts, **{"id_pattern": r"^(?:BR|FR)-\d+$", "id_format": "{}", **top})


def _table(document: Document, *rows: list[str]) -> None:
    table = document.add_table(rows=len(rows), cols=max(len(row) for row in rows))
    for i, row in enumerate(rows):
        for j, text in enumerate(row):
            table.cell(i, j).text = text


def _read(tmp_path: Path, build: Callable[[Document], object], raw: dict[str, Any]) -> ExtractionResult:
    document = DocxDocument()
    build(document)
    document.save(str(tmp_path / "spec.docx"))
    adapter = DocxSourceAdapter(rule_file_from_dict(raw))
    [doc] = adapter.discover(str(tmp_path))
    return adapter.extract(adapter.load(doc), None)


def _lines(*texts: str) -> Callable[[Document], None]:
    def build(document: Document) -> None:
        for text in texts:
            document.add_paragraph(text)

    return build


def _tables(*tables: list[list[str]]) -> Callable[[Document], None]:
    def build(document: Document) -> None:
        for rows in tables:
            _table(document, *rows)

    return build


def _ids(result: ExtractionResult) -> list[str]:
    return [str(e.properties["req_id"]) for e in result.entities]


# --- 1. IDs in a table no layout claimed -------------------------------------


def test_ids_in_a_table_no_layout_reads_are_named_with_the_table_and_column(tmp_path):
    def build(document: Document) -> None:
        document.add_heading("Booking", 1)
        _table(document, ["Ref", "Statement"], ["FR-1", "Book a slot."], ["FR-2", "Cancel it."])

    result = _read(tmp_path, build, _plain(TABLE))

    assert result.document_warning == (
        'IDs FR-1, FR-2 weren\'t read. No layout reads table 1 under "Booking" (column "Ref").'
    )


def test_an_id_read_elsewhere_is_not_reported_whatever_its_spelling(tmp_path):
    result = _read(
        tmp_path,
        _tables(
            [["ID", "Requirement"], ["FR-1", "Book a slot."]],
            [["Test case", "Covers"], ["TC-1", "FR 1"], ["TC-2", "BR_1"]],
        ),
        _rules(TABLE),
    )

    assert _ids(result) == ["FR-1"]
    assert result.document_warning is None


def test_only_the_unread_ids_of_a_traceability_table_are_reported(tmp_path):
    result = _read(
        tmp_path,
        _tables(
            [["ID", "Requirement"], ["FR-1", "Book a slot."]],
            [["Ref", "Test case"], ["FR-1", "TC-1"], ["FR-9", "TC-2"]],
        ),
        _plain(TABLE),
    )

    assert result.document_warning == (
        'ID FR-9 wasn\'t read. No layout reads table 2 (column "Ref").'
    )


def test_a_long_list_names_a_few_ids_and_tables_and_counts_the_rest(tmp_path):
    tables = [[["Ref", "Statement"], [f"FR-{i}", "x"]] for i in range(1, 9)]

    result = _read(tmp_path, _tables(*tables), _plain(TABLE))

    assert result.document_warning == (
        "IDs FR-1, FR-2, FR-3 and 5 more weren't read. No layout reads "
        'table 1 (column "Ref"); table 2 (column "Ref"); table 3 (column "Ref"); and 5 more tables.'
    )


def test_a_rule_file_without_layouts_is_quiet_about_ids_it_read(tmp_path):
    result = _read(
        tmp_path,
        _tables(
            [["BR-1", "Book a slot."]],
            [["Test case", "Covers"], ["TC-1", "BR 1"]],
        ),
        _rules(),
    )

    assert result.document_warning is None


def test_a_rule_file_without_layouts_keeps_its_warning_for_unread_ids(tmp_path):
    result = _read(
        tmp_path,
        _tables(
            [["BR-1", "Book a slot."]],
            [["Test case", "Covers"], ["TC-1", "BR-1"], ["TC-2", "BR-2"]],
        ),
        _plain(),
    )

    assert result.document_warning == (
        'IDs in column 2 ("Covers") weren\'t read: requirement IDs are read from the first column.'
    )


def test_a_rule_file_without_layouts_gets_none_of_the_new_warnings(tmp_path):
    def build(document: Document) -> None:
        document.add_paragraph("FR-7 A line.")
        _table(document, ["ID", "Requirement"], ["BR-1", "Book."], ["NFR-1", "Be fast."])

    result = _read(tmp_path, build, _plain())

    assert result.document_warning is None


# --- 2. Lines no layout read --------------------------------------------------


def test_headings_and_paragraphs_that_no_layout_reads_are_named(tmp_path):
    def build(document: Document) -> None:
        document.add_heading("FR-1 Booking", 2)
        document.add_paragraph("• FR-2: Cancel it.")

    result = _read(tmp_path, build, _plain(TABLE))

    assert result.document_warning == "IDs FR-1, FR-2 start a paragraph or heading that no layout read."


def test_a_line_about_an_id_read_elsewhere_is_not_reported(tmp_path):
    def build(document: Document) -> None:
        _table(document, ["ID", "Requirement"], ["FR-1", "Book a slot."])
        document.add_paragraph("FR 1 is replaced by the annex.")

    assert _read(tmp_path, build, _rules(TABLE)).document_warning is None


def test_table_of_contents_lines_are_not_reported(tmp_path):
    def build(document: Document) -> None:
        document.styles.add_style("toc 1", 1)
        document.add_paragraph("FR-1 Booking 3", style="toc 1")

    assert _read(tmp_path, build, _plain(TABLE)).document_warning is None


def test_a_line_taken_into_the_text_above_is_still_reported(tmp_path):
    def build(document: Document) -> None:
        document.add_heading("FR-1 Booking", 1)
        document.add_paragraph("FR-2 Cancelling.")

    result = _read(tmp_path, build, _plain(HEADING))

    assert result.entities[0].properties["body"] == "Booking\nFR-2 Cancelling."
    assert result.document_warning == "ID FR-2 starts a paragraph or heading that no layout read."


# --- 3. Rows of a claimed table -----------------------------------------------


def test_id_cells_that_match_no_pattern_in_a_table_that_was_read_are_named(tmp_path):
    def build(document: Document) -> None:
        document.add_heading("Quality", 1)
        _table(
            document,
            ["ID", "Requirement"],
            ["BR-1", "Book."],
            ["NFR-01", "Be fast."],
            ["FR-APP-1", "Start."],
            ["SRS-AGT-0004", "Register."],
            ["FR-4.3", "Export."],
            ["Total", "4"],
            ["", "A note."],
        )

    result = _read(tmp_path, build, _plain(TABLE))

    assert result.document_warning == (
        "IDs NFR-01, FR-APP-1, SRS-AGT-0004 and 1 more don't match the pattern of the layout reading their table. "
        'Their rows in table 1 under "Quality" weren\'t read.'
    )


def test_a_row_only_another_layouts_pattern_matches_is_named(tmp_path):
    nfr = {**TABLE, "id_pattern": r"^NFR-\d+$"}

    result = _read(tmp_path, _tables([["ID", "Requirement"], ["BR-1", "a"], ["NFR-1", "b"]]), _plain(TABLE, nfr))

    assert _ids(result) == ["BR-1"]
    assert result.document_warning == (
        "ID NFR-1 doesn't match the pattern of the layout reading its table. Its row in table 1 wasn't read."
    )


def test_such_a_row_is_quiet_when_its_id_was_read_elsewhere(tmp_path):
    nfr = {**PARAGRAPH, "id_pattern": r"^NFR[- ]?(\d+)$", "id_format": "NFR-{}"}

    def build(document: Document) -> None:
        _table(document, ["ID", "Requirement"], ["BR-1", "a"], ["NFR 1", "b"])
        document.add_paragraph("NFR-1: Be fast.")

    assert _read(tmp_path, build, _plain(TABLE, nfr)).document_warning is None


def test_such_a_row_is_named_even_if_its_id_is_only_a_number(tmp_path):
    numbers = {**PARAGRAPH, "id_pattern": r"^\d+\.\d+$"}

    result = _read(tmp_path, _tables([["ID", "Requirement"], ["BR-1", "a"], ["3.1", "b"]]), _plain(TABLE, numbers))

    assert result.document_warning is not None
    assert result.document_warning.startswith("ID 3.1 doesn't match")


def test_a_card_whose_id_matches_no_pattern_beside_one_that_does_is_named(tmp_path):
    build = _tables([["ID", "BR-1"], ["Description", "Book."], ["ID", "NFR-1"], ["Description", "Be fast."]])

    result = _read(tmp_path, build, _plain(CARD))

    assert result.document_warning == "ID NFR-1 doesn't match the pattern of the layout reading its table. Its row in table 1 wasn't read."


# --- 4. Unclaimed tables with a layout's headers or labels --------------------


def test_a_table_with_both_headers_and_a_new_prefix_is_named(tmp_path):
    build = _tables(
        [["ID", "Requirement"], ["BR-1", "Book."]],
        [["Change log"], ["x"]],
        [["ID", "Requirement"], ["SEC-1", "Lock."], ["SEC-2", "Log."]],
    )

    result = _read(tmp_path, build, _plain(TABLE))

    assert result.document_warning == (
        "IDs SEC-1, SEC-2 match no ID pattern, so nothing was read from table 3, "
        "despite a layout's headers or labels."
    )


def test_a_card_with_both_labels_and_a_new_prefix_is_named(tmp_path):
    result = _read(tmp_path, _tables([["ID", "SEC-1"], ["Description", "Lock."]]), _plain(CARD))

    assert result.document_warning == (
        "ID SEC-1 matches no ID pattern, so nothing was read from table 1, despite a layout's headers or labels."
    )


def test_one_header_alone_is_not_enough_to_warn(tmp_path):
    result = _read(tmp_path, _tables([["ID", "Action"], ["AI-1", "Call them."]]), _plain(TABLE, BY_ID_ONLY))

    # A layout that names only `ID` would flag every action list.
    assert result.document_warning is None


# --- The preview's list of tables to look at ----------------------------------


def test_id_shaped_tables_that_nothing_read_are_listed(tmp_path):
    def build(document: Document) -> None:
        _table(document, ["ID", "Requirement"], ["BR-1", "Book."])
        document.add_heading("Parts", 1)
        _table(document, ["Name", "Part"], *[[f"Bolt {c}", f"PN-{n}"] for n, c in enumerate("abcde", 1)])
        _table(document, ["Name", "Role"], ["Ann", "Owner"], ["Bo", "Tester"], ["ISO 9001", "Standard"])

    result = _read(tmp_path, build, _plain(TABLE))

    assert result.unread_tables == (
        UnreadTable(position=2, heading="Parts", column='column "Part"', ids=("PN-1", "PN-2", "PN-3"), id_count=5,
                    headers=("Name", "Part")),
    )
    assert result.document_warning is None


def test_a_table_the_warnings_name_is_listed_too(tmp_path):
    result = _read(tmp_path, _tables([["FR-1", "Book."]]), _plain(TABLE))

    assert result.unread_tables == (
        UnreadTable(position=1, heading="", column="column 1", ids=("FR-1",), id_count=1, headers=("FR-1", "Book.")),
    )


def test_a_rule_file_without_layouts_lists_tables_too(tmp_path):
    result = _read(tmp_path, _tables([["SEC-1", "Lock."]]), _plain())

    assert [table.ids for table in result.unread_tables] == [("SEC-1",)]
    assert result.document_warning is None


# --- An ID isn't cut at a dot or hyphen ---------------------------------------


@pytest.mark.parametrize(
    "line",
    [
        "FR-1.2 Login",
        "FR-1-2 users can sign in.",
        "FR-1\u20102 Login",
        "FR-1\u20112 Login",
        "\u2022 FR-1.2 Login",
    ],
)
def test_an_id_does_not_end_before_a_dot_or_hyphen_and_a_digit(tmp_path, line):
    result = _read(tmp_path, _lines(line), _plain(PARAGRAPH))

    assert _ids(result) == []


@pytest.mark.parametrize(
    "line",
    [
        "FR-1. Login",
        "FR-1 - Login",
        "FR-1: 2 users",
        "FR-1 2 users",
        "FR-1\u20132 users",
        "FR-1\u20142 users",
        "FR-1 .5 seconds",
    ],
)
def test_an_id_still_ends_before_other_punctuation_and_spaces(tmp_path, line):
    assert _ids(_read(tmp_path, _lines(line), _plain(PARAGRAPH))) == ["FR-1"]


def test_a_heading_number_is_not_cut(tmp_path):
    result = _read(
        tmp_path,
        lambda d: d.add_heading("3.2.1 Scope", 3),
        _plain(HEADING, id_pattern=r"^\d+\.\d+$"),
    )

    assert _ids(result) == []
    assert result.document_warning == (
        "ID 3.2.1 starts a paragraph or heading, but no ID pattern covers all of it, so it wasn't read."
    )


def test_a_pattern_that_allows_the_whole_id_reads_it(tmp_path):
    raw = _plain(PARAGRAPH, id_pattern=r"^FR-\d+(?:\.\d+)*$")

    assert _ids(_read(tmp_path, _lines("FR-1.2 Login"), raw)) == ["FR-1.2"]


def test_a_later_layout_with_a_wider_pattern_reads_the_whole_id(tmp_path):
    wider = {"kind": "paragraph", "id_pattern": r"^FR-\d+\.\d+$"}

    result = _read(tmp_path, _lines("FR-1.2 Login"), _plain(PARAGRAPH, wider))

    assert _ids(result) == ["FR-1.2"]
    assert result.document_warning is None


def test_the_whole_id_is_reported_even_when_its_start_was_read(tmp_path):
    result = _read(tmp_path, _lines("FR-1: Sign in.", "FR-1.2 Login", "FR-1-2 users"), _plain(PARAGRAPH))

    assert _ids(result) == ["FR-1"]
    assert result.document_warning == (
        "IDs FR-1.2, FR-1-2 start a paragraph or heading, but no ID pattern covers all of them, so they weren't read."
    )


def test_a_cut_line_read_as_the_text_above_is_still_reported(tmp_path):
    result = _read(tmp_path, _lines("FR-1: Sign in.", "FR-1.2 Login"), _plain(READS_ON))

    # It reads on until the next requirement, which this line isn't.
    assert result.entities[0].properties["body"] == "Sign in.\nFR-1.2 Login"
    assert result.document_warning == (
        "ID FR-1.2 starts a paragraph or heading, but no ID pattern covers all of it, so it wasn't read."
    )


def test_a_whole_id_read_from_a_table_is_not_reported(tmp_path):
    table = {**TABLE, "id_pattern": r"^FR-\d+\.\d+$"}

    def build(document: Document) -> None:
        _table(document, ["ID", "Requirement"], ["FR-1.2", "Login."])
        document.add_paragraph("FR-1.2 is tested by TC-4.")

    assert _read(tmp_path, build, _plain(table, PARAGRAPH)).document_warning is None


def test_a_table_cell_is_read_as_before(tmp_path):
    result = _read(tmp_path, _tables([["FR-1.2", "Login."]]), _plain(id_pattern=r"^FR-\d+"))

    assert _ids(result) == ["FR-1"]


@pytest.mark.parametrize(
    ("cell", "looks_like_one"),
    [("REQ 12", True), ("SEC-1", True), ("Req-1", True), ("Firefox 140", False), ("Sprint 3", False)],
)
def test_a_word_and_a_number_is_not_an_id(tmp_path, cell, looks_like_one):
    result = _read(tmp_path, _tables([[cell, "x"]]), _plain(TABLE))

    assert bool(result.unread_tables) is looks_like_one


def test_a_title_row_across_the_table_is_not_taken_for_the_header(tmp_path):
    def build(document: Document) -> None:
        _table(document, ["", ""], ["Ref", "Statement"], ["FR-1", "Book."])
        table = document.tables[0]
        table.cell(0, 0).merge(table.cell(0, 1)).text = "Booking rules"

    result = _read(tmp_path, build, _plain(TABLE))

    assert result.document_warning == 'ID FR-1 wasn\'t read. No layout reads table 1 (column "Ref").'
    assert [table.column for table in result.unread_tables] == ['column "Ref"']


@pytest.mark.parametrize("cell", ["BR-2.", "BR-3 (new)", "[NFR-4]", "NFR-4:"])
def test_punctuation_or_a_note_around_an_id_does_not_hide_it(tmp_path, cell):
    result = _read(tmp_path, _tables([["ID", "Requirement"], ["BR-1", "a"], [cell, "b"]]), _plain(TABLE))

    assert result.document_warning == (
        f"ID {cell} doesn't match the pattern of the layout reading its table. Its row in table 1 wasn't read."
    )


def test_version_numbers_are_not_ids(tmp_path):
    result = _read(tmp_path, _tables([["Version", "Date"], ["v1.0", "May"], ["V 2", "June"]]), _plain(TABLE))

    assert result.unread_tables == ()


def test_the_heading_above_a_table_is_found_without_layouts(tmp_path):
    def build(document: Document) -> None:
        document.add_heading("Security", 1)
        document.add_paragraph("About it.")
        _table(document, ["SEC-1", "Lock."])

    assert [t.heading for t in _read(tmp_path, build, _plain()).unread_tables] == ["Security"]
