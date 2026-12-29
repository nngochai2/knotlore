"""A table cell's position says which column it is in (#179): the Word adapter
keeps empty cells, tells merged cells apart by the underlying cell, and reads
documents again after the upgrade.

Every document here is built in `tmp_path`, so the tables are in plain sight.
"""

from __future__ import annotations

import hashlib
from collections.abc import Collection
from dataclasses import replace
from pathlib import Path

import pytest
from docx import Document as DocxDocument
from docx.table import Table

from app.jobs.store import HashStore, connect
from app.pipeline.core import Pipeline
from app.pipeline.fingerprint import config_fingerprint
from app.pipeline.rules.schema import ProseExtraction, RuleFile, load_rule_file
from app.pipeline.sources import docx as docx_source
from app.pipeline.sources.docx import DocxSourceAdapter
from app.pipeline.suggest import suggest_config
from app.pipeline.types import (
    DeleteReport,
    ExtractionResult,
    ExtractionVersion,
    JobResult,
    SinkReport,
)

RULE_PATH = Path(__file__).parent / "fixtures" / "br_requirements.yml"
HEADER = ["ID", "Text", "Owner"]


class _Sink:
    sink_type = "recording"

    def __init__(self) -> None:
        self.results: dict[str, ExtractionResult] = {}

    def write(self, doc_id: str, result: ExtractionResult) -> SinkReport:
        self.results[doc_id] = result
        return SinkReport(sink_type=self.sink_type)

    def delete_non_curated_for_doc(self, doc_id: str, *, keep: Collection[str] = ()) -> DeleteReport:
        return DeleteReport(deleted_count=0)


def _table(document, rows: list[list[str]]) -> Table:
    table = document.add_table(rows=len(rows), cols=len(rows[0]))
    for i, row in enumerate(rows):
        for j, text in enumerate(row):
            table.cell(i, j).text = text
    return table


def _write(path: Path, rows: list[list[str]]) -> None:
    document = DocxDocument()
    _table(document, rows)
    document.save(str(path))


def _read(path: Path, rule_file: RuleFile | None = None):
    """(loaded, extraction) of the one Word file at `path`."""
    adapter = DocxSourceAdapter(rule_file or load_rule_file(str(RULE_PATH)))
    [doc] = adapter.discover(str(path.parent))
    loaded = adapter.load(doc)
    return loaded, adapter.extract(loaded, adapter.rule_file)


def _requirements(extraction: ExtractionResult) -> list[tuple[str, str, str]]:
    return [
        (str(e.properties["req_id"]), e.name, str(e.properties["body"])) for e in extraction.entities
    ]


@pytest.mark.parametrize(
    ("row", "expected"),
    [
        pytest.param(["", "Store the amount.", "Ann"], [], id="empty-id"),
        pytest.param(["BR03", "", "Ann"], [("BR03", "BR03", "")], id="empty-text"),
        pytest.param(["BR03", "Store it.", ""], [("BR03", "Store it.", "Store it.")], id="empty-owner"),
        pytest.param(["BR03", "", ""], [("BR03", "BR03", "")], id="only-the-id"),
        pytest.param(["", "", ""], [], id="blank-row"),
    ],
)
def test_an_empty_cell_does_not_move_the_cells_after_it(tmp_path, row, expected):
    _write(tmp_path / "spec.docx", [HEADER, ["BR01", "A first one.", "Bo"], row])

    _, extraction = _read(tmp_path / "spec.docx")

    assert _requirements(extraction)[1:] == expected


def test_equal_neighbouring_cells_that_are_not_merged_stay_two_cells(tmp_path):
    _write(tmp_path / "spec.docx", [HEADER, ["BR05", "BR05", "Ann"]])

    _, extraction = _read(tmp_path / "spec.docx")

    assert _requirements(extraction) == [("BR05", "BR05", "BR05")]


def test_equal_neighbouring_cells_are_both_kept_in_the_context(tmp_path):
    _write(tmp_path / "spec.docx", [["Audited", "Yes", "Yes", "", "No"]])

    loaded, _ = _read(tmp_path / "spec.docx")

    assert loaded.content == "Audited  Yes  Yes  No"


def test_horizontally_merged_cells_are_one_cell(tmp_path):
    document = DocxDocument()
    table = document.add_table(rows=4, cols=4)
    for j, text in enumerate(["ID", "", "Text", "Owner"]):
        table.cell(0, j).text = text
    # An ID spanning two columns.
    table.cell(1, 0).merge(table.cell(1, 1)).text = "BR01"
    table.cell(1, 2).text = "Store the amount."
    table.cell(1, 3).text = "Ann"
    # A text spanning two columns, after an ID spanning two.
    table.cell(2, 0).merge(table.cell(2, 1)).text = "BR02"
    table.cell(2, 2).merge(table.cell(2, 3)).text = "Store the date."
    # An empty text spanning two columns, before the owner.
    table.cell(3, 0).text = "BR03"
    table.cell(3, 1).merge(table.cell(3, 2))
    table.cell(3, 3).text = "Ann"
    document.save(str(tmp_path / "spec.docx"))

    _, extraction = _read(tmp_path / "spec.docx")

    assert _requirements(extraction) == [
        ("BR01", "Store the amount.", "Store the amount."),
        ("BR02", "Store the date.", "Store the date."),
        ("BR03", "BR03", ""),
    ]


def test_a_vertically_merged_cell_reads_the_same_on_every_row_it_spans(tmp_path):
    document = DocxDocument()
    table = _table(document, [HEADER, ["BR01", "", "Ann"], ["BR02", "", ""]])
    table.cell(1, 1).merge(table.cell(2, 1)).text = "Store both amounts."
    table.cell(1, 2).merge(table.cell(2, 2))
    document.save(str(tmp_path / "spec.docx"))

    _, extraction = _read(tmp_path / "spec.docx")

    assert _requirements(extraction) == [
        ("BR01", "Store both amounts.", "Store both amounts."),
        ("BR02", "Store both amounts.", "Store both amounts."),
    ]


def _ingest(
    folder: Path,
    store: HashStore | None = None,
    rule_file: RuleFile | None = None,
    extraction_version: ExtractionVersion | None = None,
) -> JobResult:
    rule_file = rule_file or load_rule_file(str(RULE_PATH))
    return Pipeline().run(
        source=DocxSourceAdapter(rule_file),
        source_path=str(folder),
        sinks=[_Sink()],
        config=rule_file,
        progress=lambda doc_id, fraction: None,
        store=store,
        instance_id="specs" if store is not None else None,
        extraction_version=extraction_version,
    )


def test_a_requirement_with_no_text_is_a_warning_in_the_job_result(tmp_path):
    _write(
        tmp_path / "spec.docx",
        [HEADER, ["BR01", "A first one.", "Bo"], ["BR03", "", "Ann"], ["BR07", "", ""]],
    )

    [status] = _ingest(tmp_path).doc_statuses

    assert status.outcome == "updated"
    assert status.warning == "No text for BR03, BR07."


def test_a_requirement_with_no_text_does_not_have_the_document_read_every_run(tmp_path, monkeypatch):
    # A warning about degraded prose extraction is retried (ADR-0022); one about
    # what the document says would come back the same.
    monkeypatch.setattr(docx_source, "extract_prose_entities", lambda *args, **kwargs: ((), ()))
    rule_file = load_rule_file(str(RULE_PATH))
    rule_file = replace(
        rule_file,
        context=replace(rule_file.context, prose_extraction=ProseExtraction(id="p1", enabled=True)),
    )
    _write(tmp_path / "spec.docx", [HEADER, ["BR03", "", "Ann"]])
    store = HashStore(connect(":memory:"))
    version = ExtractionVersion(prompt_version="1", model="m")

    _ingest(tmp_path, store, rule_file, version)
    [status] = _ingest(tmp_path, store, rule_file, version).doc_statuses

    assert status.outcome == "skipped"


@pytest.mark.parametrize(
    "parser_version",
    [
        pytest.param(None, id="recorded-before-fingerprints"),
        pytest.param(1, id="read-by-the-parser-that-dropped-empty-cells"),
        pytest.param(2, id="read-by-the-parser-that-split-merged-ids"),
    ],
)
def test_a_document_read_before_the_change_is_read_again_once(tmp_path, parser_version):
    path = tmp_path / "spec.docx"
    _write(path, [HEADER, ["BR01", "", "Ann"]])
    rule_file = load_rule_file(str(RULE_PATH))
    [doc] = DocxSourceAdapter(rule_file).discover(str(tmp_path))
    store = HashStore(connect(":memory:"))
    store.set_hash(
        "specs",
        doc.doc_id,
        hashlib.md5(path.read_bytes()).hexdigest(),
        "2026-01-01T00:00:00Z",
        config_fingerprint=None if parser_version is None else config_fingerprint(rule_file, parser_version),
    )

    [first] = _ingest(tmp_path, store).doc_statuses
    [second] = _ingest(tmp_path, store).doc_statuses

    assert (first.outcome, second.outcome) == ("updated", "skipped")


@pytest.mark.parametrize("spacers", [1, 2])
def test_leading_columns_empty_in_every_row_are_ignored(tmp_path, spacers):
    pad = [""] * spacers
    _write(
        tmp_path / "spec.docx",
        [pad + ["ID", "Text"], pad + ["BR01", "Store it."], pad + ["", ""], pad + ["BR02", "Show it."]],
    )

    _, extraction = _read(tmp_path / "spec.docx")

    assert _requirements(extraction) == [
        ("BR01", "Store it.", "Store it."),
        ("BR02", "Show it.", "Show it."),
    ]
    assert extraction.document_warning is None


def test_an_empty_column_stays_ignored_when_a_blank_row_is_merged_across_it(tmp_path):
    document = DocxDocument()
    table = _table(document, [["", "ID", "Text"], ["", "", ""], ["", "BR01", "Store it."]])
    table.cell(1, 0).merge(table.cell(1, 2))
    document.save(str(tmp_path / "spec.docx"))

    _, extraction = _read(tmp_path / "spec.docx")

    assert _requirements(extraction) == [("BR01", "Store it.", "Store it.")]


def test_ids_after_a_titled_column_are_not_read_and_the_job_result_says_so(tmp_path):
    _write(
        tmp_path / "spec.docx",
        [["#", "ID", "Text"], ["", "BR01", "Store it."], ["", "BR02", "Show it."]],
    )

    _, extraction = _read(tmp_path / "spec.docx")
    [status] = _ingest(tmp_path).doc_statuses

    assert extraction.entities == ()
    assert status.warning == (
        'IDs in column 2 ("ID") weren\'t read: requirement IDs are read from the first column.'
    )


def test_the_warning_counts_the_empty_columns_that_were_ignored(tmp_path):
    _write(tmp_path / "spec.docx", [["", "#", ""], ["", "1", "BR01"]])

    [status] = _ingest(tmp_path).doc_statuses

    assert status.warning == (
        "IDs in column 3 weren't read: requirement IDs are read from the first column."
    )


def test_ids_mentioned_beside_requirements_that_were_read_are_not_a_warning(tmp_path):
    _write(tmp_path / "spec.docx", [["ID", "Text", "Related"], ["BR01", "Store it.", "BR07"]])

    [status] = _ingest(tmp_path).doc_statuses

    assert status.warning is None


def test_a_column_empty_in_only_some_rows_is_still_the_id_column(tmp_path):
    _write(tmp_path / "spec.docx", [HEADER, ["BR01", "Store it.", "Ann"], ["", "BR02", "Show it."]])

    _, extraction = _read(tmp_path / "spec.docx")

    assert _requirements(extraction) == [("BR01", "Store it.", "Store it.")]
    assert extraction.document_warning is None


def _suggested(folder: Path) -> dict[str, str]:
    result = suggest_config("docx", str(folder))
    return {s.id: s.evidence for s in result.proposal.suggestions}


def _layouts(folder: Path) -> list[dict[str, object]]:
    return suggest_config("docx", str(folder)).proposal.draft.get("layouts", [])


AMOUNT = "The system shall store the amount."
DATE = "The system shall store the date."


def test_suggesting_ignores_the_blank_rows_of_a_template(tmp_path):
    rows = [["ID", "Text"], ["BR01", AMOUNT], ["BR02", DATE]]
    _write(tmp_path / "spec.docx", rows + [["", ""]] * 4)

    assert "id_pattern" in _suggested(tmp_path)


def test_suggesting_does_not_take_the_next_column_for_an_empty_text(tmp_path):
    _write(tmp_path / "spec.docx", [HEADER, ["BR01", "", "Ann Lee"], ["BR02", "", "Bo Chen"]])

    suggested = _suggested(tmp_path)

    assert not any(key.startswith("layout:") for key in suggested)
    assert "title_from" not in suggested


def test_an_id_column_under_an_empty_header_is_named_by_its_number(tmp_path):
    _write(tmp_path / "spec.docx", [["Text", ""], [AMOUNT, "BR01"], [DATE, "BR02"]])

    [layout] = _layouts(tmp_path)

    assert (layout["id_column"], layout["text_headers"]) == (2, ["Text"])


def test_suggesting_ignores_the_same_empty_columns_as_a_run(tmp_path):
    _write(tmp_path / "spec.docx", [["", "ID", "Text"], ["", "BR01", AMOUNT], ["", "BR02", DATE]])

    assert "id_pattern" in _suggested(tmp_path)


def test_suggesting_numbers_a_column_as_a_run_does(tmp_path):
    _write(
        tmp_path / "spec.docx",
        [["", "Text", ""], ["", AMOUNT, "BR01"], ["", DATE, "BR02"]],
    )

    [layout] = _layouts(tmp_path)

    # The empty leading column is left out of the count, as a run leaves it out.
    assert layout["id_column"] == 2
