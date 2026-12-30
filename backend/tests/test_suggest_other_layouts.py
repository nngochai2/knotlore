"""Card, heading and paragraph layouts drafted from a folder (#183). Invented data."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from docx import Document

from app.pipeline.rules.engine import Line, RuleEngine, TableRow
from app.pipeline.rules.schema import rule_file_from_dict, validate_rule_file
from app.pipeline.suggest import suggest_config
from app.pipeline.suggest.docx import DocxTable, DocxTables, suggest_docx
from app.pipeline.suggest.types import Proposal

Table = list[list[str]]
Block = str | tuple[int, str] | Table

SAY = [
    "A rider unlocks a bike with the app or a card.",
    "The first half hour of every ride is free of charge.",
    "A damaged bike stays locked until a mechanic has checked it.",
    "A station with under two bikes is listed for refilling.",
]


def _rows(table: Table) -> tuple[TableRow, ...]:
    return tuple(TableRow(cells=tuple(row), columns=tuple((i, i) for i in range(len(row)))) for row in table)


def _doc(path: str, *blocks: Block) -> DocxTables:
    """Strings are paragraphs, `(level, text)` headings, lists of rows tables."""
    tables: list[DocxTable] = []
    body: list[Line | int] = []
    for block in blocks:
        if isinstance(block, str):
            body.append(Line(block))
        elif isinstance(block, tuple):
            body.append(Line(block[1], block[0]))
        else:
            body.append(len(tables))
            tables.append(DocxTable(_rows(block)))
    return DocxTables(path, tuple(tables), tuple(body))


def _read(proposal: Proposal, doc: DocxTables, draft: dict[str, Any] | None = None) -> dict[str, str]:
    engine = RuleEngine(rule_file_from_dict(draft or proposal.draft))
    reading = engine.read([doc.tables[b].rows if isinstance(b, int) else b for b in doc.blocks])
    found: dict[str, str] = {}
    for requirement in sorted(reading.requirements, key=lambda r: -r.rank):
        found[requirement.req_id] = requirement.body
    return found


def _layouts(proposal: Proposal, kind: str, applied: bool = True) -> list[dict[str, Any]]:
    return [
        s.value
        for s in proposal.suggestions
        if s.path == ("layouts",) and s.applied is applied and s.value["kind"] == kind
    ]


def _card(req_id: str, *rows: tuple[str, str], label: str = "ID") -> Table:
    return [[label, req_id], *([name, value] for name, value in rows)]


# Cards --------------------------------------------------------------------


def test_cards_with_a_familiar_prefix_are_one_layout() -> None:
    doc = _doc("a.docx", _card("FR-1", ("Name", "Unlock"), ("Description", SAY[0])), _card("FR-2", ("Name", "Free"), ("Description", SAY[1])))
    proposal = suggest_docx([doc])
    validate_rule_file(proposal.draft)
    [layout] = _layouts(proposal, "card")
    assert (layout["id_labels"], layout["text_labels"]) == (["ID"], ["Description"])
    assert _read(proposal, doc) == {"FR01": SAY[0], "FR02": SAY[1]}


def test_use_case_cards_are_unticked_and_their_cross_references_are_not_ids() -> None:
    cards = [
        _card(f"UC-{n}", ("Description", SAY[n]), ("Requirement(s)", f"FR-{n + 1}"), label="Use case ID")
        for n in range(3)
    ]
    doc = _doc("a.docx", *cards)
    proposal = suggest_docx([doc])
    assert _layouts(proposal, "card") == []
    [layout] = _layouts(proposal, "card", applied=False)
    assert layout["id_labels"] == ["Use case ID"]
    assert _read(proposal, doc) == {}


def test_a_cards_dependencies_row_never_gets_its_text() -> None:
    cards = [_card(f"FR-{n + 1}", ("Description", SAY[n]), ("Dependencies", "FR-9")) for n in range(3)]
    doc = _doc("a.docx", *cards)
    proposal = suggest_docx([doc])
    assert [layout["id_labels"] for layout in _layouts(proposal, "card")] == [["ID"]]
    assert "FR09" not in _read(proposal, doc)


def test_a_card_label_that_repeats_an_id_is_not_its_id() -> None:
    cards = [[["Parent", "FR-1"], ["Description", SAY[n]]] for n in range(2)]
    assert _layouts(suggest_docx([_doc("a.docx", *cards)]), "card") == []


def test_a_requirement_beats_a_longer_business_rule() -> None:
    long_rule = " ".join(SAY)
    cards = [_card(f"BR-{n}", ("Requirement", SAY[n]), ("Business Rule", long_rule)) for n in (1, 2)]
    doc = _doc("a.docx", *cards)
    assert _read(suggest_docx([doc]), doc) == {"BR01": SAY[1], "BR02": SAY[2]}


# Headings ------------------------------------------------------------------


def test_headings_that_start_with_an_id_are_a_layout() -> None:
    doc = _doc("a.docx", (0, "Renting"), (1, "REQ-1: Unlocking"), SAY[0], (1, "REQ-2: Time limit"), SAY[1], SAY[2])
    proposal = suggest_docx([doc])
    assert len(_layouts(proposal, "heading")) == 1
    assert _read(proposal, doc) == {"REQ01": f"Unlocking\n{SAY[0]}", "REQ02": f"Time limit\n{SAY[1]}\n{SAY[2]}"}


@pytest.mark.parametrize("heading", ["Traceability", "Test cases", "Change history"])
def test_lines_under_another_kind_of_chapter_are_listed_only(heading: str) -> None:
    proposal = suggest_docx([_doc("a.docx", (0, heading), "FR-1 " + SAY[0], "FR-2 " + SAY[1])])
    assert not [s for s in proposal.suggestions if s.path == ("layouts",)]
    assert any(f.reason == "not_included" for f in proposal.unmapped)


@pytest.mark.parametrize("word", ["FIGURE", "TABLE", "SECTION", "PHASE"])
def test_numbered_captions_are_not_ids(word: str) -> None:
    proposal = suggest_docx([_doc("a.docx", (1, f"{word} 1 Overview"), SAY[0], (1, f"{word} 2 Design"), SAY[1])])
    assert not [s for s in proposal.suggestions if s.path == ("layouts",)]


# Paragraphs ----------------------------------------------------------------


def test_a_good_and_a_bad_prefix_are_judged_apart() -> None:
    doc = _doc("a.docx", f"FR-1 {SAY[0]}", f"FR-2 {SAY[1]}", f"WH-1 {SAY[2]}", f"WH-2 {SAY[3]}")
    proposal = suggest_docx([doc])
    assert list(_read(proposal, doc)) == ["FR01", "FR02"]
    [unsure] = _layouts(proposal, "paragraph", applied=False)
    assert "WH" in unsure["id_pattern"]


def test_shall_must_or_should_supports_an_unfamiliar_prefix() -> None:
    doc = _doc("a.docx", "SEC-1 The system shall log every login.", "SEC-2 A password must be twelve characters.")
    assert len(_layouts(suggest_docx([doc]), "paragraph")) == 1


def test_research_questions_are_not_requirements() -> None:
    doc = _doc("a.docx", "RQ1 How do riders choose a station to start from?", "RQ2 When are stations empty in the city?")
    assert _layouts(suggest_docx([doc]), "paragraph") == []


def test_one_repeated_id_among_many_does_not_untick_them() -> None:
    lines = [f"FR-{n} {SAY[n % 4]}" for n in range(1, 11)]
    assert len(_layouts(suggest_docx([_doc("a.docx", *lines, lines[0])]), "paragraph")) == 1


def test_parent_and_child_ids_with_the_text_below_read_on() -> None:
    doc = _doc(
        "a.docx",
        "FR-1 Renting",
        "FR-1.1 Unlocking",
        SAY[0],
        "FR-1.2 Time limit",
        SAY[1],
        "FR-2 Care",
        "FR-2.1 Damage",
        SAY[2],
    )
    proposal = suggest_docx([doc])
    [layout] = _layouts(proposal, "paragraph")
    assert layout["reads_on"] is True
    assert _read(proposal, doc)["FR-1.1"] == f"Unlocking\n{SAY[0]}"


def test_full_sentences_do_not_read_on() -> None:
    doc = _doc("a.docx", f"FR-1 {SAY[0]}", "Ordinary text after it.", f"FR-2 {SAY[1]}")
    [layout] = _layouts(suggest_docx([doc]), "paragraph")
    assert layout.get("reads_on", False) is False


def test_a_prefix_that_mixes_titles_and_sentences_is_unticked() -> None:
    doc = _doc("a.docx", "FR-1 Renting", SAY[0], "FR-2 Care", SAY[1], f"FR-3 {SAY[2]}", f"FR-4 {SAY[3]}")
    proposal = suggest_docx([doc])
    assert _layouts(proposal, "paragraph") == []


def test_prefixes_that_differ_in_reading_on_get_a_layout_each() -> None:
    doc = _doc("a.docx", "FR-1 Renting", SAY[0], "FR-2 Care", SAY[1], f"BR-1 {SAY[2]}", f"BR-2 {SAY[3]}")
    proposal = suggest_docx([doc])
    assert sorted(layout.get("reads_on", False) for layout in _layouts(proposal, "paragraph")) == [False, True]
    assert _read(proposal, doc) == {"FR01": f"Renting\n{SAY[0]}", "FR02": f"Care\n{SAY[1]}", "BR01": SAY[2], "BR02": SAY[3]}


def test_ids_read_from_a_ticked_table_are_not_drafted_again() -> None:
    table = [["ID", "Requirement"], ["FR-1", SAY[0]], ["FR-2", SAY[1]]]
    doc = _doc("a.docx", table, "FR-1 is replaced by the rule in the annex.", "FR-2 is under review by the board.")
    proposal = suggest_docx([doc])
    assert not _layouts(proposal, "paragraph") and not _layouts(proposal, "paragraph", applied=False)


def test_ids_that_only_a_traceability_table_names_are_still_drafted() -> None:
    trace = [["Requirement", "Use case", "Test case"], ["FR-1", "UC-1", "TC-1"], ["FR-2", "UC-2", "TC-2"]]
    doc = _doc("a.docx", f"FR-1 {SAY[0]}", f"FR-2 {SAY[1]}", trace)
    proposal = suggest_docx([doc])
    assert _read(proposal, doc) == {"FR01": SAY[0], "FR02": SAY[1]}


def test_a_mention_of_a_tables_prefix_is_not_read_by_a_paragraph_layout() -> None:
    table = [["ID", "Requirement"], ["BR-1", SAY[0]], ["BR-2", SAY[1]]]
    doc = _doc("a.docx", table, f"FR-1 {SAY[2]}", f"FR-2 {SAY[3]}", "BR-3 is replaced by the rule in the annex.")
    assert sorted(_read(suggest_docx([doc]), doc)) == ["BR01", "BR02", "FR01", "FR02"]


def test_typed_numbers_are_offered_unticked() -> None:
    doc = _doc("a.docx", "3.2.1 The system shall record the weight.", "3.2.2 The system shall print a slip.")
    proposal = suggest_docx([doc])
    assert _layouts(proposal, "paragraph") == []
    [layout] = _layouts(proposal, "paragraph", applied=False)
    draft = {**proposal.draft, "layouts": [layout]}
    assert list(_read(proposal, doc, draft)) == ["3.2.1", "3.2.2"]


def test_the_same_folder_gives_the_same_draft() -> None:
    docs = [
        _doc("b.docx", (1, "REQ-1 Unlock"), SAY[0], (1, "REQ-2 Limit"), SAY[1]),
        _doc("a.docx", _card("FR-1", ("Description", SAY[0])), _card("FR-2", ("Description", SAY[1])), f"BR-1 {SAY[2]}", f"BR-2 {SAY[3]}"),
    ]
    first, second = suggest_docx(docs), suggest_docx(list(reversed(docs)))
    assert first == second
    assert [layout["kind"] for layout in first.draft["layouts"]] == ["card", "heading", "paragraph"]


def test_headings_and_lists_are_read_from_word_files(tmp_path: Path) -> None:
    document = Document()
    for n in (1, 2):
        document.add_heading(f"REQ-{n} Unlocking", 1)
        document.add_paragraph(SAY[n])
    document.add_heading("Picking", 1)
    for n in (1, 2):
        document.add_paragraph(f"BR-{n}: {SAY[n]}", style="List Bullet")
    document.save(str(tmp_path / "a.docx"))
    draft = suggest_config("docx", str(tmp_path)).proposal.draft
    assert [layout["kind"] for layout in draft["layouts"]] == ["heading", "paragraph"]




def test_an_unticked_layout_keeps_the_width_its_ids_are_written_with() -> None:
    doc = _doc("a.docx", f"WH-001 {SAY[0]}", f"WH-002 {SAY[1]}")
    proposal = suggest_docx([doc])
    [layout] = _layouts(proposal, "paragraph", applied=False)
    assert list(_read(proposal, doc, {**proposal.draft, "layouts": [layout]})) == ["WH001", "WH002"]


def test_hand_numbered_section_headings_are_not_offered() -> None:
    doc = _doc("a.docx", (2, "3.2.1 Login"), "The system shall log in.", (2, "3.2.2 Logout"), "It must log out.")
    assert not [s for s in suggest_docx([doc]).suggestions if s.path == ("layouts",)]


def test_a_description_beats_a_business_rule_row() -> None:
    cards = [
        _card(f"FR-{n}", ("Description", SAY[n]), ("Business Rule", SAY[3]), label="Requirement ID") for n in (1, 2)
    ]
    doc = _doc("a.docx", *cards)
    assert _read(suggest_docx([doc]), doc) == {"FR01": SAY[1], "FR02": SAY[2]}


@pytest.mark.parametrize("label", ["UC ID", "Use Case ID:"])
def test_a_use_case_card_with_business_rules_is_unticked(label: str) -> None:
    cards = [
        _card(f"UC-{n}", ("Description", SAY[n]), ("Business Rules", f"BR-05: {SAY[3]}"), label=label) for n in (1, 2)
    ]
    proposal = suggest_docx([_doc("a.docx", *cards)])
    assert _layouts(proposal, "card") == []
    assert [layout["text_labels"] for layout in _layouts(proposal, "card", applied=False)] == [["Description"]]


def test_a_use_case_card_with_a_prose_requirements_row_is_unticked() -> None:
    cards = [_card(f"UC-{n}", ("Use Case Name", "Unlock"), ("Requirements", SAY[n])) for n in (1, 2)]
    assert _layouts(suggest_docx([_doc("a.docx", *cards)]), "card") == []


def test_a_plain_use_case_row_does_not_make_a_requirement_card_a_use_case() -> None:
    cards = [_card(f"OBJ-{n}", ("Use case", "UC-1"), ("Requirement", SAY[n])) for n in (1, 2)]
    assert len(_layouts(suggest_docx([_doc("a.docx", *cards)]), "card")) == 1


def test_a_card_with_only_a_rule_row_is_ticked_by_its_prefix_alone() -> None:
    def proposal(prefix: str) -> Proposal:
        cards = [_card(f"{prefix}-{n}", ("Business Rule", SAY[n]), label="Rule ID") for n in (1, 2)]
        return suggest_docx([_doc("a.docx", *cards)])

    assert [layout["text_labels"] for layout in _layouts(proposal("BR"), "card")] == [["Business Rule"]]
    assert _layouts(proposal("OBJ"), "card") == []
