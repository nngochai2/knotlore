"""One unusual ID doesn't change how the others are written (#208). Invented data."""

from __future__ import annotations

from typing import Any

import pytest

from app.pipeline.rules.engine import Line, RuleEngine, TableRow
from app.pipeline.rules.schema import rule_file_from_dict
from app.pipeline.rules.unread import BodyTable, find_unread
from app.pipeline.sources.git.matching import PatternRule, find_references
from app.pipeline.suggest.correct import Document, Pick, add_layout, correct, id_pattern_from
from app.pipeline.suggest.docx import DocxTable, DocxTables, _pattern, suggest_docx
from app.pipeline.suggest.types import Proposal, apply_suggestion

SAY = [
    "The system shall record every arrival at the front desk.",
    "A clerk shall cancel a booking before the ferry leaves.",
    "The kiosk shall print a ticket once the payment clears.",
    "Staff shall be told when a locker stays open for an hour.",
    "Members shall renew their plot before the season starts.",
    "The dashboard shall show how many bikes each station holds.",
]


def _rows(*ids: str, header: tuple[str, str] = ("ID", "Requirement")) -> list[TableRow]:
    rows = [header, *((req_id, SAY[i % len(SAY)]) for i, req_id in enumerate(ids))]
    return [TableRow(tuple(row), columns=((0, 0), (1, 1))) for row in rows]


def _doc(*blocks: list[TableRow] | str, path: str = "a.docx") -> DocxTables:
    tables: list[DocxTable] = []
    body: list[Line | int] = []
    for block in blocks:
        if isinstance(block, str):
            body.append(Line(block, None))
        else:
            body.append(len(tables))
            tables.append(DocxTable(tuple(block)))
    return DocxTables(path, tuple(tables), tuple(body))


def _ids(draft: dict[str, Any], doc: DocxTables) -> list[str]:
    return [r.req_id for r in doc.read(RuleEngine(rule_file_from_dict(draft)))]


def _written(ids: list[str], *more: str) -> list[str]:
    """What a draft for `ids` writes for each of them, and then for `more`."""
    pattern = _pattern(ids, 2)
    raw = {"name": "n", "node_label": "REQUIREMENT", **pattern.settings("IGNORECASE")}
    engine = RuleEngine(rule_file_from_dict(raw))
    written = []
    for req_id in [*ids, *more]:
        found = engine.requirements_in(_rows(req_id)[1:])
        written.append(found[0].req_id if found else "-")
    return written


@pytest.mark.parametrize(
    "unusual", ["FR-15.1", "FR-1.2", "FR-1a", "FR-APP-1", "FR-1-2", "FR-1234567", "R2-5"]
)
def test_an_unusual_id_is_kept_and_the_others_are_written_one_way(unusual: str) -> None:
    assert _written(["FR-1", "FR 001", "FR-12", unusual]) == ["FR01", "FR01", "FR12", unusual]


def test_several_prefixes_with_unusual_ids_stay_apart() -> None:
    assert _written(["FR-1", "BR_1", "FR-APP-1", "NFR-2.1"]) == ["FR01", "BR01", "FR-APP-1", "NFR-2.1"]


@pytest.mark.parametrize("hyphen", ["‐", "‑"])
def test_a_no_break_hyphen_is_a_separator(hyphen: str) -> None:
    assert _written([f"FR{hyphen}1", f"FR{hyphen}2{hyphen}1"], "fr 3") == ["FR01", f"FR{hyphen}2{hyphen}1", "FR03"]


def test_a_draft_of_one_shape_is_as_before() -> None:
    assert _pattern(["BR-1", "BR2"], 2).pattern == r"^BR[-\s]*(\d+)$"
    assert _pattern(["FR-APP-1"], 2).id_format == "{}"


# Rule files saved before this, among them a suggested layout that kept every ID
# as written, and the ids they gave.
@pytest.mark.parametrize(
    ("pattern", "id_format", "found", "written"),
    [
        (r"^BR[-\s]*(\d+)$", "BR{:02d}", "BR 1", "BR01"),
        (r"^(?P<prefix>BR|FR)[-\s]*(?P<number>\d+)$", "{prefix}{number:02d}", "FR-7", "FR07"),
        (r"^(?:FR)[-\.\s]*\d+(?:[._‐‑-]\d+)*[a-z]?$", "{}", "FR-1", "FR-1"),
        (r"^(?:FR)[-\.\s]*\d+(?:[._‐‑-]\d+)*[a-z]?$", "{}", "FR-4.3", "FR-4.3"),
    ],
)
def test_saved_rules_give_the_same_ids(pattern: str, id_format: str, found: str, written: str) -> None:
    raw = {"name": "n", "node_label": "REQUIREMENT", "id_pattern": pattern, "id_format": id_format}
    [requirement] = RuleEngine(rule_file_from_dict(raw)).requirements_in(_rows(found)[1:]) or ()
    assert requirement.req_id == written


def test_a_mixed_table_layout_writes_like_the_others() -> None:
    simple = _rows("FR-1", "FR-2")
    mixed = _rows("FR-3", "FR-3.1", header=("Ref", "Statement"))
    doc = _doc(simple, mixed)

    proposal = suggest_docx([doc])

    assert _ids(proposal.draft, doc) == ["FR01", "FR02", "FR03", "FR-3.1"]
    [finding] = [f for f in proposal.unmapped if f.reason == "kept_as_written"]
    assert "`FR-3.1`" in finding.evidence and "`FR-3`" not in finding.evidence


@pytest.mark.parametrize(
    ("line", "written"),
    [
        ("FR-1.2 {}", "FR-1.2"),
        ("FR-1: {}", "FR01"),
        ("FR-1. {}", "FR01"),
        ("FR-1 - {}", "FR01"),
        ("FR-APP-1 {}", "FR-APP-1"),
    ],
)
@pytest.mark.parametrize("level", [None, 2])
def test_an_id_at_the_start_of_a_line(line: str, written: str, level: int | None) -> None:
    lines = [f"FR-7 {SAY[0]}", f"FR-8.1 {SAY[1]}", f"FR-APP-2 {SAY[2]}"]
    doc = DocxTables("a.docx", (), tuple(Line(text, level) for text in lines))
    draft = suggest_docx([doc]).draft
    later = DocxTables("b.docx", (), (Line(line.format(SAY[3]), level),))

    assert _ids(draft, doc) == ["FR07", "FR-8.1", "FR-APP-2"]
    assert _ids(draft, later) == [written]


def test_what_a_mixed_layout_reads_is_not_also_reported_unread() -> None:
    # A test table and a sentence name IDs the layouts read.
    table = _rows("FR-1", "FR-1.2", "FR-2")
    again = _rows("FR 1", "FR-1.2", header=("Test", "Covers"))
    doc = _doc(table, again, f"FR-001 {SAY[0]}")
    draft = suggest_docx([_doc(table)]).draft

    engine = RuleEngine(rule_file_from_dict(draft))
    blocks: list[Any] = [doc.tables[b].rows if isinstance(b, int) else b for b in doc.blocks]
    tables = [BodyTable(at, at + 1, str, block) for at, block in enumerate(blocks) if not isinstance(block, Line)]

    assert find_unread(engine, blocks, tables, engine.read(blocks)).ids == ()


# Width ---------------------------------------------------------------------


def _unticked(proposal: Proposal) -> list[dict[str, Any]]:
    return [s for s in proposal.suggestions if s.path == ("layouts",) and not s.applied]


def test_turning_on_a_layout_with_a_wider_id_writes_it_the_same_way() -> None:
    ticked = _rows("FR-1", "FR-2")
    # One row, so offered unticked.
    wide = _rows("FR-0001", header=("Ref", "Statement"))
    doc = _doc(ticked, wide)
    proposal = suggest_docx([doc])
    draft = dict(proposal.draft)
    [suggestion] = _unticked(proposal)

    apply_suggestion(draft, suggestion)

    assert _ids(draft, doc) == ["FR01", "FR02", "FR01"]


def test_a_picked_layout_writes_numbers_as_wide_as_the_draft() -> None:
    wide = _rows("FR-0001", header=("Ref", "Statement"))
    draft = suggest_docx([_doc(_rows("FR-1", "FR-2"))]).draft
    documents = [Document("a.docx", (("", wide),))]

    result, _ = add_layout(draft, documents, wide, Pick(1, 0), Pick(1, 1))

    assert _ids(result.data, _doc(wide)) == ["FR01"]


def test_the_default_rules_of_a_draft_with_nothing_ticked_set_no_width() -> None:
    table = _rows("FR-001")
    draft = suggest_docx([_doc(table)]).draft
    assert "layouts" not in draft

    result, _ = add_layout(draft, [Document("a.docx", (("", table),))], table, Pick(1, 0), Pick(1, 1))

    assert _ids(result.data, _doc(table)) == ["FR001"]


def test_a_changed_layout_keeps_writing_its_simple_ids_the_same_way() -> None:
    table = _rows("FR-001", "FR-002")
    draft = suggest_docx([_doc(table)]).draft
    grown = _rows("FR-1", "FR-2.1")

    result = correct(draft, [Document("a.docx", (("", grown),))], grown, Pick(1, 0), None)

    assert _ids(result.data, _doc(grown)) == ["FR001", "FR-2.1"]


# From example IDs, and IDs not in capitals ----------------------------------


def _layout_rules(**top: Any) -> dict[str, Any]:
    layout = {"id": "ly-a", "name": "a", "kind": "table", "id_headers": ["ID"], "text_headers": ["Requirement"]}
    return {"name": "n", "node_label": "REQUIREMENT", "layouts": [layout], **top}


def test_examples_are_written_as_wide_as_the_draft_writes() -> None:
    rules = _layout_rules(id_pattern=r"^FR-(\d+)$", id_format="FR{:02d}")

    found = id_pattern_from(rules, "ly-a", ["FR-0001", "FR-1.1"])

    assert [e.after for e in found.examples] == ["FR01", "FR-1.1"]


def test_examples_are_tried_whatever_the_node_label() -> None:
    rules = _layout_rules(id_pattern=r"^FR-(\d+)$", node_label="NOT_A_TYPE")

    assert id_pattern_from(rules, "ly-a", ["FR-1"]).id_format == "FR{:02d}"


@pytest.mark.parametrize("add", [False, True])
def test_a_pattern_built_by_picking_reads_ids_not_in_capitals(add: bool) -> None:
    rules = _layout_rules(id_pattern=r"^BR-(\d+)$", id_format="BR{:02d}")
    ids = ["Req-1", "Req-2"]
    # A changed layout has to read the table already; an added one must not.
    rows = _rows(*ids, header=("Ref", "Statement")) if add else _rows("BR-9", *ids)
    documents = [Document("a.docx", (("", rows),))]

    if add:
        result, _ = add_layout(rules, documents, rows, Pick(1, 0), Pick(1, 1))
    else:
        result = correct(rules, documents, rows, Pick(1, 0), None)

    # With several prefixes the prefix is kept as written (a known limit, ADR-0046).
    assert [i.upper() for i in _ids(result.data, _doc(rows))[-2:]] == ["REQ01", "REQ02"]


# Joining --------------------------------------------------------------------

# The Azure DevOps and Git rule ADR-0049 gives for every shape of ID.
EVERY_SHAPE = PatternRule(
    r"\b(?:FR[-_\s‐‑]?(\d+)(?![.\-‐‑]\d|\w)"
    r"|FR(?:-[A-Z]+)+-\d+(?:[.\-]\d+)*[a-z]?\b"
    r"|FR[-_\s‐‑]?\d+(?:(?:[._\-‐‑]\d+)+[a-z]?|[a-z])\b)",
    "IGNORECASE",
    "FR{:02d}",
)


def test_the_documented_rule_for_work_items_and_commits_writes_ids_as_word_does() -> None:
    ids = ["FR‑1", "FR 12", "FR_13", "FR-15.1", "FR-1-2", "FR-1a", "FR-APP-1"]
    text = "Covers FR‑1, FR 12, FR_13, FR-15.1, FR-1-2, FR-1a and FR-APP-1, an FR-1-based change."

    assert find_references(text, (), EVERY_SHAPE).requirement_ids == tuple(sorted({*_written(ids), "FR01"}))
