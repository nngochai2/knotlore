"""Correcting a Word draft from picked cells (#184). Every table is invented."""

from __future__ import annotations

from typing import Any

import pytest

from app.pipeline.rules.engine import Line, TableRow
from app.pipeline.suggest.correct import Document, Pick, Refused, add_layout, changes, correct, engine_of, marked

TABLE: dict[str, Any] = {"id": "ly-a", "name": "a", "kind": "table", "id_headers": ["ID"], "text_headers": ["Requirement"]}


def _rules(*layouts: dict[str, Any], **top: Any) -> dict[str, Any]:
    return {
        "name": "Invented",
        "node_label": "REQUIREMENT",
        "id_pattern": r"^FR[-\s]*(\d+)$",
        "id_format": "FR{:02d}",
        "layouts": list(layouts),
        **top,
    }


def _rows(*rows: list[str]) -> list[TableRow]:
    return [TableRow(tuple(row)) for row in rows]


def _doc(name: str, *tables: list[TableRow]) -> Document:
    return Document(name, tuple(("", table) for table in tables))


TITLED = _rows(["ID", "Requirement", "Title"], ["FR-1", "Must", "Widgets are listed."], ["FR-2", "May", "Widgets are sorted."])


def test_the_marked_cells_are_where_the_layout_reads_from() -> None:
    now = marked(_rules(TABLE), TITLED, "FR02")

    assert (now.layout_id, now.id, now.text) == ("ly-a", Pick(2, 0), Pick(2, 1))


def test_a_picked_text_header_goes_first_and_the_others_stay() -> None:
    documents = [_doc("a", TITLED)]

    result = correct(_rules(TABLE), documents, TITLED, None, Pick(1, 2))

    [layout] = result.data["layouts"]
    assert (layout["id"], layout["text_headers"]) == ("ly-a", ["Title", "Requirement"])
    diff = changes(_rules(TABLE), result.data, documents)
    assert [(a.req_id, a.text, b.text) for a, b in diff.changed] == [
        ("FR01", "Must", "Widgets are listed."),
        ("FR02", "May", "Widgets are sorted."),
    ]
    assert (diff.gained, diff.lost, diff.total) == ((), (), 2)


def test_other_ids_in_the_picked_column_extend_the_pattern_and_lose_nothing() -> None:
    other = _rows(["ID", "Requirement"], ["FR-7", "Orders are kept."])
    swapped = _rows(["ID", "Code", "Requirement"], ["FR-8", "BR-1", "Stock is kept."])
    documents = [_doc("a", other, swapped)]
    before = _rules(TABLE)

    result = correct(before, documents, swapped, Pick(1, 1), None)

    diff = changes(before, result.data, documents)
    [layout] = result.data["layouts"]
    assert layout["id_headers"] == ["Code", "ID"]
    assert {r.text for r in diff.lost} == set()
    assert [(a.req_id, b.req_id) for a, b in diff.changed] == [("FR08", "BR01")]


HEADERLESS_TEXT = _rows(["ID", "Requirement", ""], ["FR-1", "Must", "Widgets are listed."])


def test_a_column_without_a_header_changes_the_layout_when_it_reads_no_other_table() -> None:
    result = correct(_rules(TABLE), [_doc("a", HEADERLESS_TEXT)], HEADERLESS_TEXT, None, Pick(1, 2))

    [layout] = result.data["layouts"]
    assert (layout["text_column"], "text_headers" in layout, result.separate) == (3, False, False)


def test_it_gets_a_layout_of_its_own_when_others_stay_as_they_were() -> None:
    picked = _rows(["Ref", "Requirement", ""], ["FR-1", "Must", "Widgets are listed."])
    by_ref = {**TABLE, "id_headers": ["ID", "Ref"]}
    other = _rows(["ID", "Requirement"], ["FR-7", "Orders are kept."])
    documents = [_doc("a", picked, other)]

    result = correct(_rules(by_ref), documents, picked, None, Pick(1, 2))

    own, original = result.data["layouts"]
    assert (result.separate, original) == (True, by_ref)
    assert (own["id_headers"], own["text_column"]) == (["Ref"], 3)
    diff = changes(_rules(by_ref), result.data, documents)
    assert [(a.text, b.text) for a, b in diff.changed] == [("Must", "Widgets are listed.")]


def test_it_is_refused_when_other_tables_would_be_read_differently() -> None:
    other = _rows(["ID", "Requirement", "Note"], ["FR-7", "Orders are kept.", "-"])

    with pytest.raises(Refused, match="no header"):
        correct(_rules(TABLE), [_doc("a", HEADERLESS_TEXT, other)], HEADERLESS_TEXT, None, Pick(1, 2))


def test_a_new_layout_takes_the_picked_tables_prefixes_only() -> None:
    features = _rows(["Code", "Name"], ["FE-1", "Kiosk widgets"], ["FE-2", "Kiosk orders"])
    changes_log = _rows(["Code", "Name"], ["CHG-1", "Renamed a field"])
    documents = [_doc("a", features, changes_log)]

    result, others = add_layout(_rules(TABLE), documents, features, Pick(1, 0), Pick(1, 1))

    layout = result.data["layouts"][-1]
    assert (layout["id_headers"], layout["text_headers"]) == (["Code"], ["Name"])
    assert [(o.prefix, o.count, o.example) for o in others] == [("CHG", 1, "CHG-1")]
    assert [r.req_id for r in changes(_rules(TABLE), result.data, documents).gained] == ["FE01", "FE02"]

    result, others = add_layout(_rules(TABLE), documents, features, Pick(1, 0), Pick(1, 1), ["CHG"])
    assert [(o.prefix, o.included) for o in others] == [("CHG", True)]
    assert len(changes(_rules(TABLE), result.data, documents).gained) == 3


def test_remembering_what_was_read_changes_no_result() -> None:
    """Reading again with a layout added, moved or changed gives what reading
    the document for the first time would."""
    paragraph = {"id": "ly-p", "name": "p", "kind": "paragraph", "id_pattern": r"^SR-(\d+)", "reads_on": True}
    heading = {"id": "ly-h", "name": "h", "kind": "heading", "id_pattern": r"^BR-(\d+)"}
    titled = {**TABLE, "id": "ly-t", "text_headers": ["Title"]}
    codes = {"id": "ly-c", "name": "c", "kind": "table", "id_headers": ["Code"], "id_pattern": r"^FE-(\d+)"}
    code_table = _rows(["Code", "Name"], ["FE-1", "Kiosk widgets"])
    blocks = (
        Line("BR-1 Widgets are kept", 1),
        Line("For seven years.", None),
        Line("SR-1 The kiosk prints.", None),
        Line("And it beeps.", None),
        ("", code_table),
        Line("Once more.", None),
        ("", TITLED),
        Line("SR-2 The kiosk stops.", None),
    )
    kept = Document("a", blocks)
    for layouts in (
        [TABLE, paragraph, heading],
        [titled, TABLE, paragraph, heading],
        [codes, titled, paragraph, heading],
        [paragraph, heading, TABLE, codes],
        [TABLE, paragraph, heading],
    ):
        engine = engine_of(_rules(*layouts))
        assert kept.read(engine) == Document("a", blocks).read(engine)


def test_other_prefixes_are_found_under_the_header_wherever_it_stands() -> None:
    features = _rows(["Code", "Name"], ["FE-1", "Kiosk widgets"])
    swapped = _rows(["Name", "Code"], ["Renamed a field", "CHG-1"])

    _, others = add_layout(_rules(TABLE), [_doc("a", features, swapped)], features, Pick(1, 0), Pick(1, 1))

    assert [(o.prefix, o.example) for o in others] == [("CHG", "CHG-1")]


def test_ids_are_taken_by_column_where_a_row_has_a_merged_cell() -> None:
    merged = TableRow(("Kiosk", "FE-2", "Kiosk orders"), columns=((0, 0), (1, 0), (2, 1), (3, 2)))
    plain = [TableRow(cells, columns=((0, 0), (1, 1), (2, 2), (3, 3))) for cells in
             (("Area", "Part", "Code", "Name"), ("Hall", "Till", "FE-1", "Kiosk widgets"))]
    rows = [*plain, merged]

    result, _ = add_layout(_rules(TABLE), [_doc("a", rows)], rows, Pick(1, 2), Pick(1, 3))

    assert [r.req_id for r in changes(_rules(TABLE), result.data, [_doc("a", rows)]).gained] == ["FE01", "FE02"]


def test_the_marks_are_on_the_columns_read_not_the_first_cell_with_the_id() -> None:
    rows = _rows(["ID", "Depends on", "Requirement"], ["FR-1", "FR-2", "Kept."], ["FR-2", "-", "Sorted."])
    layout = {**TABLE, "text_headers": ["Requirement"]}

    now = marked(_rules(layout), rows, "FR02")

    assert (now.id, now.text) == (Pick(2, 0), Pick(2, 2))


def test_a_headerless_pick_doesnt_take_in_tables_nothing_read() -> None:
    unread = _rows(["ID", "Owner"], ["FR-9", "Ann"])

    with pytest.raises(Refused, match="no header"):
        correct(_rules(TABLE), [_doc("a", HEADERLESS_TEXT, unread)], HEADERLESS_TEXT, None, Pick(1, 2))


def test_the_picked_cell_has_to_hold_an_id() -> None:
    rows = _rows(["ID", "Requirement"], ["Login", "Kept."], ["FR-9", "Sorted."])

    with pytest.raises(Refused, match="doesn't look like an ID"):
        correct(_rules(TABLE), [_doc("a", rows)], rows, Pick(1, 0), None)


def test_a_card_takes_the_label_left_of_the_picked_value() -> None:
    card = {"id": "ly-c", "name": "c", "kind": "card", "id_labels": ["ID"], "text_labels": ["Description"]}
    rows = _rows(["ID", "FR-1"], ["Description", "See below"], ["Statement", "Widgets are listed."])

    result = correct(_rules(card), [_doc("a", rows)], rows, None, Pick(2, 1))

    assert result.data["layouts"][0]["text_labels"] == ["Statement", "Description"]
    with pytest.raises(Refused, match="label"):
        correct(_rules(card), [_doc("a", rows)], rows, None, Pick(2, 0))
