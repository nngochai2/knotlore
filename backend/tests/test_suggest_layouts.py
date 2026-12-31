"""Table layouts drafted from a folder (#183, ADR-0046 amendment). Invented data."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
from docx import Document

from app.pipeline.rules.engine import RuleEngine, TableRow
from app.pipeline.rules.schema import rule_file_from_dict, validate_rule_file
from app.pipeline.suggest import as_dict, suggest_config
from app.pipeline.suggest.docx import DocxTable, DocxTables, suggest_docx
from app.pipeline.suggest.types import Proposal, apply_suggestion

LONG = [
    "The system shall record every arrival at the front desk.",
    "A clerk can cancel a booking before the ferry leaves.",
    "The kiosk prints a ticket once the card payment clears.",
    "Staff are told when a locker stays open for an hour.",
    "Members renew their plot before the season starts in spring.",
    "The dashboard shows how many bikes each station holds.",
]


def _rows(table: list[list[str]]) -> tuple[TableRow, ...]:
    return tuple(TableRow(cells=tuple(row), columns=tuple((i, i) for i in range(len(row)))) for row in table)


def _doc(path: str, *tables: list[list[str]], headings: tuple[str, ...] = ()) -> DocxTables:
    return DocxTables(
        path,
        tuple(DocxTable(_rows(t), headings[i] if i < len(headings) else "") for i, t in enumerate(tables)),
    )


def _table(header: list[str], ids: list[str], *columns: list[str]) -> list[list[str]]:
    filled = columns or ([LONG[i % len(LONG)] for i in range(len(ids))],)
    return [header, *([req_id, *(c[i] for c in filled)] for i, req_id in enumerate(ids))]


def _read(draft: dict[str, Any], table: list[list[str]]) -> dict[str, str]:
    rule_file = rule_file_from_dict(draft)
    found = RuleEngine(rule_file).requirements_in(_rows(table))
    return {r.req_id: r.body for r in found or ()}


def _layouts(proposal: Proposal, applied: bool = True) -> list[dict[str, Any]]:
    return [s.value for s in proposal.suggestions if s.path == ("layouts",) and s.applied is applied]


def test_the_text_column_is_found_past_a_priority_column() -> None:
    table = _table(["ID", "Priority", "Requirement"], ["FR-1", "FR-2", "FR-3"], ["Must"] * 3, LONG[:3])
    proposal = suggest_docx([_doc("a.docx", table)])
    validate_rule_file(proposal.draft)
    assert _read(proposal.draft, table) == {"FR01": LONG[0], "FR02": LONG[1], "FR03": LONG[2]}


def test_two_names_for_the_text_column_are_one_layout() -> None:
    first = _table(["ID", "Category", "Requirement"], ["FR-1", "FR-2"], ["Desk", "Gate"], LONG[:2])
    second = _table(["ID", "Requirement Description"], ["FR-3", "FR-4"], LONG[2:4])
    proposal = suggest_docx([_doc("a.docx", first, second)])
    [layout] = _layouts(proposal)
    assert layout["text_headers"] == ["Requirement", "Requirement Description"]
    assert _read(proposal.draft, first) == {"FR01": LONG[0], "FR02": LONG[1]}
    assert _read(proposal.draft, second) == {"FR03": LONG[2], "FR04": LONG[3]}


def test_tables_that_want_opposite_columns_get_a_layout_each() -> None:
    titles = ["Arrivals", "Cancelling"]
    first = _table(["ID", "Description", "Requirement"], ["FR-1", "FR-2"], LONG[:2], titles)
    second = _table(["ID", "Description", "Requirement"], ["FR-3", "FR-4"], titles, LONG[2:4])
    proposal = suggest_docx([_doc("a.docx", first, second)])
    # Same headers, so no layout could tell them apart: a wrong text would look right.
    assert _layouts(proposal) == []
    assert all("another column" in s.evidence for s in proposal.suggestions if s.path == ("layouts",))


def test_several_prefixes_share_a_layout_and_stay_apart() -> None:
    table = _table(["ID", "Requirement"], ["BR-1", "FR-1", "NFR-12"])
    proposal = suggest_docx([_doc("a.docx", table)])
    assert proposal.draft["id_format"] == "{prefix}{number:02d}"
    assert list(_read(proposal.draft, table)) == ["BR01", "FR01", "NFR12"]


def test_dotted_and_hyphenated_ids_are_kept_as_written_by_their_own_layout() -> None:
    simple = _table(["ID", "Requirement"], ["BR-1", "BR-2"])
    dotted = _table(["Ref", "Statement"], ["FR-APP-1", "FR-4.3", "SRS-AGT-0004"])
    proposal = suggest_docx([_doc("a.docx", simple, dotted)])
    assert proposal.draft["id_format"] == "BR{:02d}"
    assert list(_read(proposal.draft, simple)) == ["BR01", "BR02"]
    assert list(_read(proposal.draft, dotted)) == ["FR-APP-1", "FR-4.3", "SRS-AGT-0004"]
    assert any(f.reason == "kept_as_written" for f in proposal.unmapped)


@pytest.mark.parametrize(
    "ids",
    [
        ["REQ_1", "REQ_2", "REQ_3"],  # #190
        ["REQ 1", "REQ 2"],
        ["UR1", "UR2"],
        ["FR.1", "FR.2"],
        ["FR-1a", "FR-1b", "FR-1"],
        ["FR-1.1", "FR-11", "FR-1-1"],
        ["BR_1", "FR-2", "NFR 003"],
    ],
)
def test_a_drafted_pattern_matches_its_ids_and_never_merges_them(ids: list[str]) -> None:
    table = _table(["ID", "Requirement"], ids)
    proposal = suggest_docx([_doc("a.docx", table)])
    assert len(_read(proposal.draft, table)) == len(ids)


@pytest.mark.parametrize(
    ("header", "ids", "heading"),
    [
        (["Version", "Change"], ["V-1", "V-2"], "Change history"),
        (["Test case", "Description"], ["TC-1", "TC-2"], ""),
        (["ID", "Description", "Likelihood"], ["RISK-1", "RISK-2"], "Risks"),
        (["Part number", "Description", "Price"], ["PN-1", "PN-2"], ""),
        (["ID", "Action", "Due"], ["AI-1", "AI-2"], ""),
    ],
)
def test_other_kinds_of_table_are_listed_and_not_offered(header: list[str], ids: list[str], heading: str) -> None:
    columns = [LONG[:2]] + [["x", "y"]] * (len(header) - 2)
    proposal = suggest_docx([_doc("a.docx", _table(header, ids, *columns), headings=(heading,))])
    assert _layouts(proposal) == _layouts(proposal, applied=False) == []
    assert any(f.reason == "not_included" and ids[0] in f.evidence for f in proposal.unmapped)


def test_a_traceability_table_is_not_read() -> None:
    defined = _table(["ID", "Requirement"], ["FR-1", "FR-2"])
    trace = [["Requirement", "Use case", "Test case"], ["FR-1", "UC-1", "TC-1"], ["FR-2", "UC-2", "TC-2"]]
    proposal = suggest_docx([_doc("a.docx", defined, trace)])
    assert len(_layouts(proposal)) == 1
    assert _read(proposal.draft, trace) == {}


def test_a_traceability_table_with_the_same_headers_is_still_read() -> None:
    """A known limit: nothing about its headers or IDs tells it apart."""
    defined = _table(["ID", "Requirement"], ["FR-1", "FR-2"])
    trace = _table(["ID", "Requirement"], ["FR-1", "FR-2"], ["See the desk design", "See the gate design"])
    proposal = suggest_docx([_doc("a.docx", defined, trace)])
    assert _read(proposal.draft, trace)["FR01"] == "See the desk design"


def test_a_weak_column_name_with_an_unfamiliar_prefix_is_unticked() -> None:
    table = _table(["ID", "Description"], ["AC-1", "AC-2"])
    proposal = suggest_docx([_doc("a.docx", table)])
    assert _layouts(proposal) == []
    [layout] = _layouts(proposal, applied=False)
    assert "layouts" not in proposal.draft
    # Ticked, it is a valid config that reads the table.
    draft = dict(proposal.draft)
    [suggestion] = [s for s in proposal.suggestions if s.path == ("layouts",)]
    apply_suggestion(draft, suggestion)
    validate_rule_file(draft)
    assert len(_read(draft, table)) == 2


def test_a_weak_column_name_is_ticked_when_its_prefix_is_supported() -> None:
    strong = _table(["ID", "Requirement"], ["XY-1", "XY-2"])
    weak = _table(["Ref", "Description"], ["XY-3", "XY-4"])
    proposal = suggest_docx([_doc("a.docx", strong, weak)])
    assert _read(proposal.draft, weak) != {}


def test_tables_without_a_header_are_named_by_column_number() -> None:
    table = [[f"FR-{i}", LONG[i]] for i in range(3)]
    proposal = suggest_docx([_doc("a.docx", table)])
    [layout] = _layouts(proposal)
    assert (layout["id_column"], layout["text_column"]) == (1, 2)


def test_the_evidence_names_the_columns_and_counts_what_was_read() -> None:
    notes = ["Raised at the desk", "Asked for by staff"]
    table = _table(["ID", "Description", "Requirement"], ["FR-1", "FR-2"], notes, LONG[:2])
    proposal = suggest_docx([_doc("a.docx", table)])
    [evidence] = [s.evidence for s in proposal.suggestions if s.path == ("layouts",)]
    assert "2 requirements in 1 document" in evidence
    assert "text under `Requirement`" in evidence and "not `Description`" in evidence


def test_layout_ids_and_order_are_stable() -> None:
    documents = [
        _doc("b.docx", _table(["Ref", "Statement"], ["BR-1", "BR-2", "BR-3"])),
        _doc("a.docx", _table(["ID", "Requirement"], ["FR-1", "FR-2"])),
    ]
    first, second = suggest_docx(documents), suggest_docx(list(reversed(documents)))
    assert first == second
    ids = [layout["id"] for layout in first.draft["layouts"]]
    assert ids == sorted(ids) and len(set(ids)) == len(ids)
    assert all(re.fullmatch(r"ly-suggested-\d\d-[a-z0-9-]+", i) for i in ids)


def test_the_sample_takes_files_from_each_subfolder(tmp_path: Path) -> None:
    for folder, prefix in (("a", "FR"), ("b", "BR"), ("z", "UR")):
        (tmp_path / folder).mkdir()
        for n in range(3):
            document = Document()
            table = document.add_table(rows=3, cols=2)
            for r, row in enumerate([["ID", "Requirement"], [f"{prefix}-{n}1", LONG[0]], [f"{prefix}-{n}2", LONG[1]]]):
                for c, text in enumerate(row):
                    table.cell(r, c).text = text
            document.save(str(tmp_path / folder / f"{n}.docx"))
    result = as_dict(suggest_config("docx", str(tmp_path), limits=_three()))
    assert result["draft"]["id_pattern"].startswith("^(?P<prefix>BR|FR|UR)")


def _three() -> Any:
    from app.pipeline.suggest.types import Limits

    return Limits(max_docx=3, seconds=3600.0)


@pytest.mark.parametrize(
    ("header", "prefix"),
    [
        # A lone `F` also numbers features and findings.
        (["Ref", "Description"], "F"),
        # "Statement" within a longer name doesn't say it holds requirements.
        (["ID", "Objective Statement"], "OBJ"),
    ],
)
def test_weak_evidence_is_left_unticked(header: list[str], prefix: str) -> None:
    proposal = suggest_docx([_doc("a.docx", _table(header, [f"{prefix}-1", f"{prefix}-2"]))])
    assert _layouts(proposal) == []
    assert len(_layouts(proposal, applied=False)) == 1


def test_a_lone_f_is_ticked_under_a_requirement_header() -> None:
    proposal = suggest_docx([_doc("a.docx", _table(["ID", "Requirement"], ["F-1", "F-2"]))])
    assert len(_layouts(proposal)) == 1


@pytest.mark.parametrize("prefix", ["CR", "AI"])
def test_a_requirement_header_wins_over_an_id_prefix(prefix: str) -> None:
    """`CR` is also a customer requirement."""
    proposal = suggest_docx([_doc("a.docx", _table(["ID", "Requirement"], [f"{prefix}-1", f"{prefix}-2"]))])
    assert len(_layouts(proposal)) == 1


@pytest.mark.parametrize("name", ["Business rule", "Business Rules", "Rule Statement"])
def test_business_rules_are_requirements(name: str) -> None:
    proposal = suggest_docx([_doc("a.docx", _table(["ID", name], ["OBJ-1", "OBJ-2"]))])
    assert len(_layouts(proposal)) == 1
