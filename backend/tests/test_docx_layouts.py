"""Table layouts (ADR-0049, #182 part 1) and merged ID cells (#189): a rule
file can say which columns hold the ID and the text, one layout per kind of
table.

Every document here is invented and built in `tmp_path`, so the tables are in
plain sight. They are patterns seen in real specs, and separate from the test
set of `fixtures/word_specs/` (#180).
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest
from docx import Document as DocxDocument
from jsonschema import ValidationError

from app.configs.templates import rule_count
from app.pipeline.rules.engine import format_requirement_id
from app.pipeline.rules.schema import rule_file_from_dict, validate_rule_file
from app.pipeline.sources.docx import DocxSourceAdapter
from app.pipeline.types import ExtractionResult

Rows = Sequence[Sequence[str]]


def _rules(layouts: list[dict[str, Any]] | None = None, **top: Any) -> dict[str, Any]:
    raw: dict[str, Any] = {
        "name": "Invented specs",
        "node_label": "REQUIREMENT",
        "id_pattern": r"^(?:BR|FR)-?\d+$",
        **top,
    }
    if layouts is not None:
        raw["layouts"] = [
            {"id": f"ly-{i}", "name": f"Layout {i}", "kind": "table", **layout} for i, layout in enumerate(layouts, 1)
        ]
    return raw


BY_HEADER = {"id_headers": ["ID"], "text_headers": ["Requirement", "Requirement Description"]}


def _save(path: Path, *tables: Rows) -> Path:
    document = DocxDocument()
    for rows in tables:
        table = document.add_table(rows=len(rows), cols=max(len(row) for row in rows))
        for i, row in enumerate(rows):
            for j, text in enumerate(row):
                table.cell(i, j).text = text
        document.add_paragraph("")
    document.save(str(path))
    return path


def _read(path: Path, raw: dict[str, Any]) -> ExtractionResult:
    adapter = DocxSourceAdapter(rule_file_from_dict(raw))
    [doc] = adapter.discover(str(path.parent))
    return adapter.extract(adapter.load(doc), None)


def _texts(result: ExtractionResult) -> list[tuple[str, str]]:
    return [(str(e.properties["req_id"]), str(e.properties["body"])) for e in result.entities]


# --- Columns: by header or by position -------------------------------------


def test_a_priority_column_before_the_text_is_not_read_as_the_text(tmp_path):
    path = _save(
        tmp_path / "spec.docx",
        [["ID", "Priority", "Requirement"], ["BR-1", "Must", "Store the amount."], ["BR-2", "Could", "Show it."]],
    )

    assert _texts(_read(path, _rules()))[0] == ("BR-1", "Must")
    assert _texts(_read(path, _rules([BY_HEADER]))) == [("BR-1", "Store the amount."), ("BR-2", "Show it.")]


def test_columns_are_found_by_header_in_any_order_under_either_name(tmp_path):
    path = _save(
        tmp_path / "spec.docx",
        [["ID", "Category", "Requirement"], ["BR-1", "Fees", "Charge a fee."]],
        [["Requirement  description", "Owner", "id"], ["Print a slip.", "Ann", "BR-2"]],
    )

    assert _texts(_read(path, _rules([BY_HEADER]))) == [("BR-1", "Charge a fee."), ("BR-2", "Print a slip.")]


def test_the_header_row_is_the_first_one_with_a_name_from_each_list(tmp_path):
    path = _save(
        tmp_path / "spec.docx",
        [["BR-9", "A caption", ""], ["ID", "Owner", "Requirement"], ["BR-1", "Ann", "Charge a fee."]],
    )

    assert _texts(_read(path, _rules([BY_HEADER]))) == [("BR-1", "Charge a fee.")]


def test_the_earliest_name_in_the_list_wins(tmp_path):
    path = _save(
        tmp_path / "spec.docx",
        [["ID", "Requirement Description", "Requirement"], ["BR-1", "A long note.", "Charge a fee."]],
    )

    assert _texts(_read(path, _rules([BY_HEADER]))) == [("BR-1", "Charge a fee.")]


def test_a_header_names_a_grid_column_so_merged_cells_do_not_shift_it(tmp_path):
    document = DocxDocument()
    table = document.add_table(rows=2, cols=4)
    for j, text in enumerate(["ID", "Area", "Owner", "Requirement"]):
        table.cell(0, j).text = text
    table.cell(1, 0).text = "BR-1"
    table.cell(1, 1).merge(table.cell(1, 2)).text = "Fees"
    table.cell(1, 3).text = "Charge a fee."
    document.save(str(tmp_path / "spec.docx"))

    assert _texts(_read(tmp_path / "spec.docx", _rules([BY_HEADER]))) == [("BR-1", "Charge a fee.")]


def test_columns_by_number_with_no_header_row(tmp_path):
    path = _save(tmp_path / "spec.docx", [["Charge a fee.", "Ann", "BR-1"]])

    assert _texts(_read(path, _rules([{"id_column": 3, "text_column": 1}]))) == [("BR-1", "Charge a fee.")]


def test_without_a_text_column_the_text_is_the_cell_after_the_id(tmp_path):
    path = _save(tmp_path / "spec.docx", [["#", "Ref", "Wording"], ["1", "BR-1", "Charge a fee."]])

    assert _texts(_read(path, _rules([{"id_headers": ["Ref"]}]))) == [("BR-1", "Charge a fee.")]
    assert _texts(_read(path, _rules([{"id_column": 2}]))) == [("BR-1", "Charge a fee.")]


def test_a_row_with_no_text_under_its_header_is_still_a_requirement(tmp_path):
    path = _save(tmp_path / "spec.docx", [["Requirement", "ID"], ["", "BR-1"]])

    result = _read(path, _rules([BY_HEADER]))

    assert _texts(result) == [("BR-1", "")]
    assert result.document_warning == "No text for BR-1."


@pytest.mark.parametrize("layout", [BY_HEADER, {"text_column": 2}], ids=["by-header", "by-number"])
def test_a_note_merged_across_the_id_and_text_columns_is_not_a_requirement(tmp_path, layout):
    document = DocxDocument()
    table = document.add_table(rows=3, cols=2)
    for j, text in enumerate(["ID", "Requirement"]):
        table.cell(0, j).text = text
    table.cell(1, 0).text = "BR-1"
    table.cell(1, 1).text = "Charge a fee."
    table.cell(2, 0).merge(table.cell(2, 1)).text = "BR-1 is reviewed yearly."
    document.save(str(tmp_path / "spec.docx"))

    result = _read(tmp_path / "spec.docx", _rules([layout], id_pattern=r"^BR-\d+"))

    assert _texts(result) == [("BR-1", "Charge a fee.")]
    assert result.document_warning is None


# --- Choosing a layout ------------------------------------------------------


def test_each_table_is_read_by_the_first_layout_that_reads_something_from_it(tmp_path):
    path = _save(
        tmp_path / "spec.docx",
        [["ID", "Priority", "Requirement"], ["BR-1", "Must", "Charge a fee."]],
        [["ID", "Wording"], ["BR-2", "Print a slip."]],
    )

    result = _read(path, _rules([BY_HEADER, {"id_headers": ["ID"]}]))

    assert _texts(result) == [("BR-1", "Charge a fee."), ("BR-2", "Print a slip.")]
    assert [e.rule_id for e in result.entities] == ["ly-1", "ly-2"]


def test_a_traceability_table_without_the_text_header_is_not_read(tmp_path):
    path = _save(
        tmp_path / "spec.docx",
        [["ID", "Requirement"], ["FR-1", "Take a booking."]],
        [["FR ID", "BR ID", "Test case"], ["FR-1", "BR-4", "TC-1"]],
    )

    result = _read(path, _rules([BY_HEADER]))

    assert _texts(result) == [("FR-1", "Take a booking.")]
    # BR-4 is read nowhere in the document, so it is reported (ADR-0049 section 6).
    assert result.document_warning == 'ID BR-4 wasn\'t read. No layout reads table 2 (column "BR ID").'


def test_nothing_is_read_that_no_layout_reads_and_it_stays_context(tmp_path):
    path = _save(tmp_path / "spec.docx", [["BR-1", "Charge a fee."]])
    adapter = DocxSourceAdapter(rule_file_from_dict(_rules([BY_HEADER])))
    [doc] = adapter.discover(str(tmp_path))

    loaded = adapter.load(doc)

    assert adapter.extract(loaded, None).entities == ()
    assert loaded.content == "BR-1  Charge a fee."
    assert path.exists()


# --- Patterns: per layout, inheritance, named parts --------------------------


def test_a_layout_inherits_the_pattern_format_and_flags(tmp_path):
    path = _save(tmp_path / "spec.docx", [["ID", "Text"], ["br 7", "Charge a fee."]])
    raw = _rules([{}], id_pattern=r"^BR\s*(\d+)$", id_format="BR{:02d}", id_flags="IGNORECASE")

    assert _texts(_read(path, raw)) == [("BR07", "Charge a fee.")]


def test_a_layout_with_its_own_pattern_inherits_neither_format_nor_flags(tmp_path):
    path = _save(tmp_path / "spec.docx", [["ID", "Text"], ["UC-7", "Book a pitch."], ["uc-8", "Pay."]])
    raw = _rules([{"id_pattern": r"^UC-\d+$"}], id_format="BR{:02d}", id_flags="IGNORECASE")

    assert _texts(_read(path, raw)) == [("UC-7", "Book a pitch.")]


def test_a_layout_can_change_only_how_ids_are_written(tmp_path):
    path = _save(tmp_path / "spec.docx", [["ID", "Text"], ["br 7", "Charge a fee."]])
    raw = _rules([{"id_format": "REQ{}"}], id_pattern=r"^BR\s*(\d+)$", id_flags="IGNORECASE")

    assert _texts(_read(path, raw)) == [("REQ7", "Charge a fee.")]


def test_named_parts_keep_several_prefixes_apart(tmp_path):
    path = _save(
        tmp_path / "spec.docx",
        [["ID", "Requirement"], ["FR_1", "Take a booking."], ["BR 02", "Charge a fee."], ["NFR-3", "Be quick."]],
        [["ID", "Requirement"], ["BR3", "Print a slip."]],
    )
    raw = _rules(id_pattern=r"^(?P<prefix>FR|BR|NFR)[-_ ]?(?P<number>\d+)$", id_format="{prefix}-{number:02d}")

    assert [req_id for req_id, _ in _texts(_read(path, raw))] == ["FR-01", "BR-02", "NFR-03", "BR-03"]


@pytest.mark.parametrize(
    ("pattern", "id_format", "text", "expected"),
    [
        (r"(?P<prefix>BR)-(?P<number>\w+)", "{prefix}-{number:02d}", "BR-2a", "BR-2a"),
        (r"(?P<prefix>BR)?-?(?P<number>\d+)", "{prefix:s}-{number}", "7", "7"),
        (r"(?P<prefix>BR)-(?P<number>\d+)", "{prefix}{number}", "BR-007", "BR7"),
        (r"BR(\d+)", "BR{:02d}", "BR7", "BR07"),
        (r"(?P<prefix>[A-Z]+-)?(?P<number>\d+)", "{prefix}{number:02d}", "7", "7"),
    ],
)
def test_format_with_named_parts(pattern, id_format, text, expected):
    match = __import__("re").match(pattern, text)

    assert format_requirement_id(match, id_format) == expected


# --- Merged ID cells (#189) --------------------------------------------------


def _merged(path: Path, *, merge_text: bool = False) -> None:
    document = DocxDocument()
    table = document.add_table(rows=5, cols=3)
    rows = [["ID", "Requirement", "Owner"], ["BR-1", "First part.", "Ann"], ["", "Second part.", "Bo"]]
    rows += [["", "", "Cy"], ["BR-2", "Another.", "Di"]]
    for i, row in enumerate(rows):
        for j, text in enumerate(row):
            table.cell(i, j).text = text
    table.cell(1, 0).merge(table.cell(3, 0)).text = "BR-1"
    if merge_text:
        table.cell(1, 1).merge(table.cell(3, 1)).text = "The whole text."
    document.save(str(path))


@pytest.mark.parametrize("layouts", [None, [BY_HEADER], [{}]], ids=["no-layouts", "by-header", "by-position"])
def test_rows_under_one_merged_id_are_one_requirement(tmp_path, layouts):
    _merged(tmp_path / "spec.docx")

    result = _read(tmp_path / "spec.docx", _rules(layouts))

    assert _texts(result) == [("BR-1", "First part.\nSecond part."), ("BR-2", "Another.")]
    assert result.document_warning is None


def test_a_text_cell_merged_with_its_id_is_read_once(tmp_path):
    _merged(tmp_path / "spec.docx", merge_text=True)

    assert _texts(_read(tmp_path / "spec.docx", _rules()))[0] == ("BR-1", "The whole text.")


def test_equal_ids_in_separate_cells_are_not_joined_and_are_a_warning(tmp_path):
    path = _save(tmp_path / "spec.docx", [["ID", "Text"], ["BR-1", "Old."], ["BR-1", "New."]])

    result = _read(path, _rules())

    assert _texts(result) == [("BR-1", "New.")]
    assert result.document_warning == "BR-1 is written more than once. Only one of each was kept."


# --- The same ID twice -------------------------------------------------------


def test_the_earliest_layout_keeps_a_repeated_id_wherever_its_table_is(tmp_path):
    path = _save(
        tmp_path / "spec.docx",
        [["ID", "Test case"], ["FR-1", "TC-1"], ["FR-2", "TC-2"]],
        [["ID", "Requirement"], ["FR-1", "Take a booking."], ["FR-2", "Cancel it."]],
        [["ID", "Test case"], ["FR-1", "TC-3"]],
    )

    result = _read(path, _rules([BY_HEADER, {"id_headers": ["ID"]}]))

    assert _texts(result) == [("FR-1", "Take a booking."), ("FR-2", "Cancel it.")]
    assert [e.rule_id for e in result.entities] == ["ly-1", "ly-1"]
    assert result.document_warning == "FR-1, FR-2 are written more than once. Only one of each was kept."


def test_within_one_layout_the_last_in_reading_order_is_kept(tmp_path):
    path = _save(
        tmp_path / "spec.docx",
        [["ID", "Requirement"], ["FR-1", "Old."]],
        [["ID", "Requirement"], ["FR-1", "New."]],
    )

    assert _texts(_read(path, _rules([BY_HEADER]))) == [("FR-1", "New.")]


# --- Ids don't involve layouts ----------------------------------------------


def test_a_one_entry_list_gives_the_same_ids_as_no_list(tmp_path):
    path = _save(
        tmp_path / "spec.docx",
        [["ID", "Text"], ["BR-1", "Charge a fee."], ["BR-2", ""]],
        [["Ref", "Note"], ["x", "y"]],
    )

    plain = _read(path, _rules())
    listed = _read(path, _rules([{}]))

    assert [(e.id, e.name, e.properties) for e in listed.entities] == [
        (e.id, e.name, e.properties) for e in plain.entities
    ]
    assert {e.rule_id for e in plain.entities} == {"id-pattern-match"}
    assert {e.rule_id for e in listed.entities} == {"ly-1"}


# --- The schema --------------------------------------------------------------


def test_a_list_of_table_layouts_is_valid():
    validate_rule_file(_rules([BY_HEADER, {"id_column": 2, "text_column": 4}, {"id_pattern": "^UC"}]))


@pytest.mark.parametrize(
    "layouts",
    [
        pytest.param([], id="empty"),
        pytest.param([{"id_headers": []}], id="no-header-names"),
        pytest.param([{"id_column": 0}], id="column-zero"),
        pytest.param([{"reads_on": True}], id="another-kind's-setting"),
    ],
)
def test_a_layout_that_would_do_nothing_cannot_be_saved(layouts):
    with pytest.raises(ValidationError):
        validate_rule_file(_rules(layouts))


@pytest.mark.parametrize("part", ["id", "text"])
def test_a_header_and_a_number_for_one_column_are_an_error(part):
    layout = {f"{part}_headers": ["ID"], f"{part}_column": 1}

    with pytest.raises(ValueError, match=f"{part}_headers and {part}_column"):
        validate_rule_file(_rules([layout]))


def test_layout_ids_are_unique_across_the_rule_lists():
    raw = _rules([{}], category_signals=[{"id": "ly-1", "name": "Fees", "pattern": "fee"}])

    with pytest.raises(ValueError, match="duplicate rule id 'ly-1'"):
        validate_rule_file(raw)


def test_a_config_card_counts_layouts():
    assert rule_count("docx", _rules([{}, {}])) == 2


@pytest.mark.parametrize("id_format", ["{}", "FR{:02d}"])
def test_an_optional_first_group_that_took_no_part_keeps_the_id_as_found(tmp_path, id_format):
    path = _save(tmp_path / "spec.docx", [["FR-1", "Take a booking."]])

    result = _read(path, _rules(id_pattern=r"^FR(-[A-Z]+)?-\d+$", id_format=id_format))

    assert _texts(result) == [("FR-1", "Take a booking.")]
