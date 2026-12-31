"""What wasn't read from a Word document (ADR-0049 section 6).

Extends the #179 warning, for rule files with `layouts`, to four cases:

1. IDs matching a layout's pattern in a table no layout read;
2. headings and paragraphs starting with such an ID that no layout read, or
   with an ID that a pattern matches only the start of;
3. ID cells of a table that was read which the pattern of the layout reading
   it doesn't match;
4. a table no layout read that has a layout's headers or labels, and IDs that
   match no pattern.

In 1 to 3 an ID that was read elsewhere in the document isn't reported.
Each ID is first recorded with its place; the sentences are written from
those records, which a preview also shows (#184).

Also lists the unread tables with a column of IDs, which a preview shows.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from typing import Literal

from app.pipeline.rules.engine import (
    AFTER_ID,
    Block,
    CompiledLayout,
    Line,
    Reading,
    RuleEngine,
    TableRow,
    cells_beside,
    cut_id,
    header_row,
    id_at_start,
    id_index,
    written_id,
)
from app.pipeline.rules.schema import CardLayout, TableLayout
from app.pipeline.types import UnreadId, UnreadTable

# What looks like an ID, whatever the patterns say: letters, then a number.
# `BR01`, `FR-APP-1`, `FR-4.3`, `SRS-AGT-0004`. A space alone joins them only
# after capitals (`REQ 12`), so that `Firefox 140` isn't one.
# The ASCII hyphen last: in a class it then stands for itself.
_HYPHENS = "\u2010\u2011-"
ID_SHAPED = re.compile(
    # A version such as `v1.0` isn't one.
    rf"(?![Vv]\.?\s?\d)"
    rf"(?:[A-Z]{{1,10}}\s|"
    rf"[A-Za-z]{{1,10}}(?:[_{_HYPHENS}][A-Za-z][A-Za-z0-9]{{0,9}}){{0,3}}(?:\s?[_{_HYPHENS}]\s?|\.)?)"
    rf"\d{{1,6}}(?:[._{_HYPHENS}]\d{{1,6}}){{0,4}}[a-z]?"
)

# What may stand around an ID in its cell: brackets, punctuation, a note.
_AROUND = re.compile(r"^[\[(【]+|(?:\s*[(（][^()（）]*[)）]|[\])】.:;,：。]+)+$")


def _looks_like_id(cell: str) -> bool:
    return ID_SHAPED.fullmatch(_AROUND.sub("", cell)) is not None


# How many IDs, and tables, a message names before counting the rest.
_NAMED = 3
_HEADING_LENGTH = 40


@dataclass(frozen=True)
class BodyTable:
    """A table of the document's body."""

    # Its place among the blocks and its number among the tables from 1.
    at: int
    position: int
    # Looked up only for a table that is mentioned.
    heading_above: Callable[[], str]
    rows: Sequence[TableRow]

    @property
    def heading(self) -> str:
        return " ".join(self.heading_above().split())


@dataclass(frozen=True)
class Unread:
    # Sentences for the document's warning.
    remarks: tuple[str, ...] = ()
    tables: tuple[UnreadTable, ...] = ()
    # The IDs the sentences are about, one record for each place.
    ids: tuple[UnreadId, ...] = ()


def find_unread(engine: RuleEngine, blocks: Sequence[Block], tables: Sequence[BodyTable], reading: Reading) -> Unread:
    """The warnings are for rule files with layouts; the tables, for any."""
    unclaimed = [table for table in tables if table.at not in reading.claimed]
    listed = tuple(found for table in unclaimed if (found := _id_shaped_table(table)) is not None)
    layouts = engine.layouts
    if not layouts:
        return Unread(tables=listed)

    read = {requirement.req_id for requirement in reading.requirements}
    unclaimed_ids, unclaimed_places = _in_unclaimed_tables(layouts, unclaimed, read)
    started_ids, cut_ids = _in_lines(layouts, blocks, reading, read)
    claimed_ids = _in_claimed_tables(layouts, tables, reading, read)
    familiar_ids = _in_familiar_tables(layouts, unclaimed)
    remarks = [
        _unclaimed_remark(unclaimed_ids, unclaimed_places),
        *_line_remarks(started_ids, cut_ids),
        _claimed_remark(tables, claimed_ids),
        _familiar_remark(tables, familiar_ids),
    ]
    return Unread(
        tuple(remark for remark in remarks if remark),
        listed,
        (*unclaimed_ids, *started_ids, *cut_ids, *claimed_ids, *familiar_ids),
    )


def _unread_id(matches: Iterable[tuple[CompiledLayout, re.Match[str]]], read: set[str]) -> str | None:
    """The ID as the first matching layout writes it, unless any layout's
    spelling of it was read."""
    written = [written_id(match, layout.spec.id_format) for layout, match in matches]
    return written[0] if written and not read.intersection(written) else None


def _matches_a_pattern(layouts: Sequence[CompiledLayout], cell: str) -> bool:
    return any(layout.id_re.match(cell) for layout in layouts)


def _unknown_ids(layouts: Sequence[CompiledLayout], cells: Iterable[str]) -> list[str]:
    """The cells that look like IDs and match no pattern."""
    return [cell for cell in cells if _looks_like_id(cell) and not _matches_a_pattern(layouts, cell)]


def _columns(row: TableRow) -> Iterable[tuple[int, str]]:
    """(grid column, text) of each cell, a merged one once."""
    seen: set[int] = set()
    for column, index in row.columns or tuple((i, i) for i in range(len(row.cells))):
        if index not in seen:
            seen.add(index)
            yield column, row.cells[index]


def _column_name(rows: Sequence[TableRow], column: int, layouts: Sequence[CompiledLayout]) -> str:
    # A title merged across the table is above the header, not it.
    top = next((row for row in rows if len(row.cells) > 1), rows[0])
    index = top.cell_at(column)
    header = " ".join(top.cells[index].split()) if index is not None else ""
    if header and not _looks_like_id(header) and not _matches_a_pattern(layouts, header):
        return f'column "{header}"'
    return f"column {column + 1}"


def _place(table: BodyTable) -> str:
    heading = table.heading
    if len(heading) > _HEADING_LENGTH:
        heading = f"{heading[:_HEADING_LENGTH].rstrip()}…"
    return f'table {table.position} under "{heading}"' if heading else f"table {table.position}"


def _ids(ids: Sequence[str]) -> str:
    named = ", ".join(ids[:_NAMED])
    more = f" and {len(ids) - _NAMED} more" if len(ids) > _NAMED else ""
    return f"{'ID' if len(ids) == 1 else 'IDs'} {named}{more}"


def _places(places: Sequence[str]) -> str:
    named = "; ".join(places[:_NAMED])
    left = len(places) - _NAMED
    return f"{named}; and {left} more {'table' if left == 1 else 'tables'}" if left > 0 else named


def _beside(row: TableRow, cell: str) -> str:
    """What stands beside an ID in its row: the longest other cell that is
    not an ID itself."""
    others = (other for other in row.cells if other != cell and not _looks_like_id(other))
    return max(others, key=len, default="")


def _in_table(
    reason: Literal["not_read", "other_form"],
    layouts: Sequence[CompiledLayout],
    table: BodyTable,
    row: TableRow,
    column: int,
    req_id: str,
    cell: str,
) -> UnreadId:
    name = _column_name(table.rows, column, layouts)
    return UnreadId(reason, req_id, _beside(row, cell), table.position, table.heading, name)


def _in_unclaimed_tables(
    layouts: Sequence[CompiledLayout], unclaimed: Sequence[BodyTable], read: set[str]
) -> tuple[list[UnreadId], list[str]]:
    """The records, and where the sentence says they are: each table with its
    columns from left to right."""
    records: list[UnreadId] = []
    places: list[str] = []
    for table in unclaimed:
        columns: set[int] = set()
        for row in table.rows:
            for column, cell in _columns(row):
                matches = ((layout, match) for layout in layouts if (match := layout.id_re.match(cell)))
                found = _unread_id(matches, read)
                if found is not None:
                    records.append(_in_table("not_read", layouts, table, row, column, found, cell))
                    columns.add(column)
        if columns:
            names = ", ".join(_column_name(table.rows, column, layouts) for column in sorted(columns))
            places.append(f"{_place(table)} ({names})")
    return records, places


def _unclaimed_remark(records: Sequence[UnreadId], places: Sequence[str]) -> str:
    ids = list(dict.fromkeys(record.req_id for record in records))
    if not ids:
        return ""
    verb = "wasn't" if len(ids) == 1 else "weren't"
    return f"{_ids(ids)} {verb} read. No layout reads {_places(places)}."


def _after(text: str, req_id_end: int) -> str:
    """The text of a line after its ID."""
    after = AFTER_ID.match(text, req_id_end)
    return text[after.end() if after else req_id_end :].strip()


def _in_lines(
    layouts: Sequence[CompiledLayout], blocks: Sequence[Block], reading: Reading, read: set[str]
) -> tuple[list[UnreadId], list[UnreadId]]:
    """Of the lines no layout read: those starting with an ID, and those whose
    ID no pattern covers all of."""
    started: list[UnreadId] = []
    cut: list[UnreadId] = []
    heading = ""
    for at, block in enumerate(blocks):
        if not isinstance(block, Line):
            continue
        text = block.text.strip()
        if block.level is not None and text:
            heading = " ".join(text.split())
        # A line taken into the requirement above counts as not read.
        if at in reading.started:
            continue
        matches = [(layout, found) for layout in layouts if (found := id_at_start(layout.id_re, text))]
        if matches:
            found_id = _unread_id([(layout, found[0]) for layout, found in matches], read)
            if found_id is not None:
                match, matched = matches[0][1]
                beside = _after(matched, match.end())
                started.append(UnreadId("not_read", found_id, beside, None, heading, None))
            continue
        # The longest, where patterns stop at different places.
        whole = max((i for layout in layouts if (i := cut_id(layout.id_re, text))), key=len, default=None)
        if whole is not None and whole not in read:
            beside = _after(text, text.index(whole) + len(whole))
            cut.append(UnreadId("other_form", whole, beside, None, heading, None))
    return started, cut


def _line_remarks(started: Sequence[UnreadId], cut: Sequence[UnreadId]) -> tuple[str, str]:
    ids = list(dict.fromkeys(record.req_id for record in started))
    cut_ids = list(dict.fromkeys(record.req_id for record in cut))
    unread_remark = cut_remark = ""
    if ids:
        verb = "starts" if len(ids) == 1 else "start"
        unread_remark = f"{_ids(ids)} {verb} a paragraph or heading that no layout read."
    if cut_ids:
        one = len(cut_ids) == 1
        cut_remark = (
            f"{_ids(cut_ids)} {'starts' if one else 'start'} a paragraph or heading, but no ID pattern covers all of "
            f"{'it' if one else 'them'}, so {'it wasn' if one else 'they weren'}'t read."
        )
    return unread_remark, cut_remark


def _data_id_cells(layout: CompiledLayout, rows: Sequence[TableRow]) -> list[tuple[TableRow, int, str]]:
    """What stands where the layout looks for IDs: (row, grid column, text)."""
    spec = layout.spec
    if isinstance(spec, CardLayout):
        beside: list[tuple[TableRow, int, str]] = []
        for label in spec.id_labels:
            for row in rows:
                # A card's ID is in the cell after its label.
                values = cells_beside([row], (label,))
                beside.extend((row, _grid_column(row, row.cells, value), value) for value in values)
        return beside
    assert isinstance(spec, TableLayout)
    header = header_row(spec, rows)
    if header is None:
        return []
    first, id_grid, _ = header
    cells: list[tuple[TableRow, int, str]] = []
    for row in rows[first:]:
        at = id_index(spec, row, id_grid)
        # A row merged into one cell is a note or a section title.
        if at is None or (len(row.cells) == 1 and len(row.columns) > 1):
            continue
        column = next((column for column, index in _columns_of(row) if index == at), at)
        cells.append((row, column, row.cells[at]))
    return cells


def _columns_of(row: TableRow) -> Sequence[tuple[int, int]]:
    return row.columns or tuple((i, i) for i in range(len(row.cells)))


def _grid_column(row: TableRow, cells: Sequence[str], value: str) -> int:
    """The grid column of the first cell after the first that reads `value`."""
    at = next((i for i in range(1, len(cells)) if cells[i].strip() == value), 0)
    return next((column for column, index in _columns_of(row) if index == at), at)


def _unread_row_id(
    layouts: Sequence[CompiledLayout], reader: CompiledLayout, cell: str, read: set[str]
) -> str | None:
    """The ID of a row the layout reading its table left out, if it is one to
    report: any layout's pattern matches it, or it looks like an ID."""
    if reader.id_re.match(cell):
        return None
    matches = [(layout, match) for layout in layouts if (match := layout.id_re.match(cell))]
    if matches:
        return _unread_id(matches, read)
    return cell if _looks_like_id(cell) else None


def _in_claimed_tables(
    layouts: Sequence[CompiledLayout], tables: Sequence[BodyTable], reading: Reading, read: set[str]
) -> list[UnreadId]:
    by_id = {layout.spec.id: layout for layout in layouts}
    records: list[UnreadId] = []
    for table in tables:
        rule_id = reading.claimed.get(table.at)
        if rule_id is None:
            continue
        for row, column, cell in _data_id_cells(by_id[rule_id], table.rows):
            found = _unread_row_id(layouts, by_id[rule_id], cell, read)
            if found is not None:
                matched = _matches_a_pattern(layouts, cell)
                reason: Literal["not_read", "other_form"] = "not_read" if matched else "other_form"
                records.append(_in_table(reason, layouts, table, row, column, found, cell))
    return records


def _claimed_remark(tables: Sequence[BodyTable], records: Sequence[UnreadId]) -> str:
    ids = list(dict.fromkeys(record.req_id for record in records))
    if not ids:
        return ""
    positions = {record.table for record in records}
    places = [_place(table) for table in tables if table.position in positions]
    one = len(ids) == 1
    return (
        f"{_ids(ids)} {'doesn' if one else 'don'}'t match the pattern of the layout reading "
        f"{'its' if one else 'their'} table. "
        f"{'Its row' if one else 'Their rows'} in {_places(places)} {'wasn' if one else 'weren'}'t read."
    )


def _in_familiar_tables(layouts: Sequence[CompiledLayout], unclaimed: Sequence[BodyTable]) -> list[UnreadId]:
    records: list[UnreadId] = []
    for table in unclaimed:
        for layout in layouts:
            spec = layout.spec
            if isinstance(spec, TableLayout):
                # Both headers: a layout naming only `ID` would flag every action list.
                if not (spec.id_headers and spec.text_headers):
                    continue
            elif not (isinstance(spec, CardLayout) and cells_beside(table.rows, spec.text_labels)):
                continue
            for row, column, cell in _data_id_cells(layout, table.rows):
                if _unknown_ids(layouts, [cell]):
                    records.append(_in_table("other_form", layouts, table, row, column, cell, cell))
    return records


def _familiar_remark(tables: Sequence[BodyTable], records: Sequence[UnreadId]) -> str:
    ids = list(dict.fromkeys(record.req_id for record in records))
    if not ids:
        return ""
    positions = {record.table for record in records}
    places = [_place(table) for table in tables if table.position in positions]
    verb = "matches" if len(ids) == 1 else "match"
    return (
        f"{_ids(ids)} {verb} no ID pattern, so nothing was read from {_places(places)}, "
        "despite a layout's headers or labels."
    )


def _id_shaped_table(table: BodyTable) -> UnreadTable | None:
    """The table, if at least half of one column's cells look like IDs. The
    first row counts only if it does: otherwise it is a header."""
    values: dict[int, list[str]] = {}
    for at, row in enumerate(table.rows):
        for column, cell in _columns(row):
            if cell and (at > 0 or _looks_like_id(cell)):
                values.setdefault(column, []).append(cell)
    for column in sorted(values):
        ids = [cell for cell in values[column] if _looks_like_id(cell)]
        if ids and len(ids) * 2 >= len(values[column]):
            unique = tuple(dict.fromkeys(ids))
            return UnreadTable(
                position=table.position,
                heading=table.heading,
                column=_column_name(table.rows, column, ()),
                ids=unique[:_NAMED],
                id_count=len(unique),
                headers=tuple(" ".join(cell.split()) for cell in table.rows[0].cells if cell.strip()),
            )
    return None
