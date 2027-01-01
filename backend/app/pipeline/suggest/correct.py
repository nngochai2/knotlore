"""Correct a Word draft by example (#184): from the cells the user picks in one
table, work out the change to the rules.

Pure: rules as their parsed YAML, and documents as `body_blocks` gives them.
The whole layout changes, never one row, so every result is compared with what
the rules read before (`changes`)."""

from __future__ import annotations

import copy
import re
import string
import uuid
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from app.pipeline.rules.engine import (
    Block,
    Line,
    Memo,
    Requirement,
    RuleEngine,
    TableRow,
    column_named,
    header_row,
    parse_flags,
    written_id,
)
from app.pipeline.rules.engine import id_index as id_index_of
from app.pipeline.rules.schema import CardLayout, TableLayout, rule_file_from_dict
from app.pipeline.suggest.docx import _pattern, _width
from app.pipeline.suggest.tables import family, looks_like_id


class Refused(Exception):
    """A pick that can't be made into a safe change. The message is for the user."""


_NO_IDS = "The cells in that column don't look like IDs. Pick the cell that holds the ID."


@dataclass(frozen=True)
class Document:
    name: str
    # Paragraphs, and each table as (the heading above it, its rows).
    blocks: tuple[Line | tuple[str, list[TableRow]], ...]
    # What its parts gave before, so only a changed layout is read again.
    memo: Memo = field(default_factory=Memo, compare=False)

    @property
    def tables(self) -> list[tuple[str, list[TableRow]]]:
        return [block for block in self.blocks if not isinstance(block, Line)]

    def read(self, engine: RuleEngine) -> tuple[Requirement, ...]:
        blocks: list[Block] = [b if isinstance(b, Line) else b[1] for b in self.blocks]
        # A few readings of it, so that what is kept between requests stays small (#222).
        self.memo.trim(100 + 4 * len(self.blocks))
        return engine.read(blocks, self.memo).requirements


@dataclass(frozen=True)
class Pick:
    """A cell: its row from 0, and the first grid column it covers."""

    row: int
    column: int


@dataclass(frozen=True)
class Marked:
    """What reads a table now, and the cells it takes the ID and text from, in
    the row asked about or else the first it reads."""

    layout_id: str | None
    id: Pick | None
    text: Pick | None


def engine_of(data: dict[str, Any]) -> RuleEngine:
    return RuleEngine(rule_file_from_dict(data))


def columns_of(row: TableRow) -> list[tuple[int, int, int]]:
    """(first grid column, how many it covers, index) of each cell."""
    found: dict[int, list[int]] = {}
    for column, index in row.columns or tuple((i, i) for i in range(len(row.cells))):
        found.setdefault(index, []).append(column)
    return [(columns[0], len(columns), index) for index, columns in found.items()]


def _index(row: TableRow, column: int) -> int:
    at = row.cell_at(column)
    if at is None:
        raise Refused("That row has no cell there.")
    return at


def _column(row: TableRow, index: int) -> int:
    return next(column for column, _, at in columns_of(row) if at == index)


def marked(data: dict[str, Any], rows: Sequence[TableRow], req_id: str | None = None) -> Marked:
    """Where the layout reading `rows` takes a requirement from."""
    engine = engine_of(data)
    found = engine.requirements_in(rows)
    if not found:
        return Marked(None, None, None)
    requirement = next((r for r in found if r.req_id == req_id), found[0])
    spec = next((x.spec for x in engine.layouts if x.spec.id == requirement.rule_id), None)
    id_at, text_at = None, None
    if isinstance(spec, TableLayout):
        id_at, text_at = _cells_read(spec, rows, requirement.id_text)
    elif isinstance(spec, CardLayout):
        id_at = _value_beside(rows, spec.id_labels, requirement.id_text)
        text_at = _value_beside(rows, spec.text_labels, requirement.body)
    return Marked(requirement.rule_id, id_at, text_at)


def _cells_read(spec: TableLayout, rows: Sequence[TableRow], id_text: str) -> tuple[Pick | None, Pick | None]:
    """The ID and text cells a table layout takes the requirement `id_text` from."""
    header = header_row(spec, rows)
    if header is None:
        return None, None
    first, id_grid, text_grid = header
    for at, row in enumerate(rows[first:], start=first):
        index = id_index_of(spec, row, id_grid)
        if index is None or row.cells[index] != id_text:
            continue
        if text_grid is not None:
            text = row.cell_at(text_grid)
        else:
            text = spec.text_column - 1 if spec.text_column is not None else index + 1
        beside = None if text is None or text >= len(row.cells) or text == index else Pick(at, _column(row, text))
        return Pick(at, _column(row, index)), beside
    return None, None


def _value_beside(rows: Sequence[TableRow], labels: Sequence[str], value: str) -> Pick | None:
    """The cell of a card that holds `value` after one of `labels`."""
    wanted = [" ".join(label.split()).casefold() for label in labels]
    for label in wanted:
        for at, row in enumerate(rows):
            for index in range(1, len(row.cells)):
                named = " ".join(row.cells[index - 1].split()).casefold() == label
                if named and row.cells[index].strip() == value.strip():
                    return Pick(at, _column(row, index))
    return None


def _loosely(cell: str) -> str:
    """The ID as any of its spellings: `FR-007` and `FR7`."""
    return re.sub(r"(?<![0-9])0+(?=[0-9])", "", re.sub(r"[^0-9a-z]+", "", cell.casefold()))


def guess(rows: Sequence[TableRow], req_id: str | None = None) -> tuple[Pick | None, Pick | None]:
    """The cells to start a pick from, in a row nothing is marked in: the one
    with `req_id` or else the first with an ID, and its longest other cell."""
    wanted = _loosely(req_id) if req_id else None
    with_ids = [
        (at, row, index)
        for at, row in enumerate(rows)
        for index, cell in enumerate(row.cells)
        if looks_like_id(cell.strip())
    ]
    found = next((f for f in with_ids if wanted and _loosely(f[1].cells[f[2]]) == wanted), None)
    if found is None:
        if not with_ids:
            return None, None
        found = with_ids[0]
    at, row, index = found
    others = [i for i in range(len(row.cells)) if i != index and row.cells[i].strip()]
    text = max(others, key=lambda i: len(row.cells[i]), default=None)
    return Pick(at, _column(row, index)), None if text is None else Pick(at, _column(row, text))


def _id_cells(rows: Sequence[TableRow], column: int) -> list[str]:
    """The IDs under a grid column: a cell merged earlier in a row shifts the
    indexes of those after it."""
    found = []
    for row in rows:
        at = row.cell_at(column)
        if at is not None and looks_like_id(row.cells[at]):
            found.append(row.cells[at])
    return found


def _check_is_id(cell: str) -> None:
    if not looks_like_id(cell.strip()):
        shown = " ".join(cell.split())[:40]
        raise Refused(f'"{shown}" doesn\'t look like an ID. Pick the cell that holds the ID.' if shown else _NO_IDS)


def _name_over(rows: Sequence[TableRow], column: int, id_column: int) -> str:
    """The header over a grid column: in the last row of several cells above the
    first ID. "" where there is none, or where the name wouldn't find this
    column again."""
    first = next((i for i, row in enumerate(rows) if _id_cells([row], id_column)), None)
    above = [row for row in rows[: first or 0] if len(row.cells) > 1]
    if not above:
        return ""
    header = above[-1]
    at = header.cell_at(column)
    if at is None:
        return ""
    name = " ".join(header.cells[at].split())
    if not name or looks_like_id(name) or column_named(header, (name,)) != column:
        return ""
    return name


def _quoted(names: Sequence[str]) -> str:
    return " or ".join(f'"{name}"' for name in names)


def layout_name(layout: dict[str, Any]) -> str:
    id_place = (
        f"under {_quoted(layout['id_headers'])}"
        if layout.get("id_headers")
        else f"in column {layout.get('id_column') or 1}"
    )
    if layout.get("text_headers"):
        text_place = f"under {_quoted(layout['text_headers'])}"
    elif layout.get("text_column"):
        text_place = f"in column {layout['text_column']}"
    else:
        text_place = "in the column after it"
    return f"Tables with the ID {id_place} and the text {text_place}"


def _width_in(data: dict[str, Any], ids: Sequence[str]) -> int:
    """The number width of a layout added to or changed in `data`: the one the
    other layouts write, so that an ID isn't written two ways (#208), else what
    `ids` need. Of several, the rule file's own where it is used, else the most
    common, the widest of equals. Without layouts it is used if it reads any of
    `ids`: a draft with nothing ticked still holds the default rules."""

    def widths(settings: dict[str, Any]) -> list[int]:
        return [int(w) for w in re.findall(r":0(\d+)d", str(settings.get("id_format", "")))]

    layouts = data.get("layouts", [])
    if layouts:
        used = any("id_pattern" not in layout for layout in layouts)
    else:
        used = any(re.match(data["id_pattern"], i, re.IGNORECASE) for i in ids)
    if used:
        if top := widths(data):
            return top[0]
    found = Counter(w for layout in layouts for w in widths(layout))
    return max(found, key=lambda w: (found[w], w)) if found else _width(ids)


def _flags_for(pattern: str, flags: str, ids: Sequence[str]) -> str:
    """`flags`, ignoring case where `ids` need it: the builder writes prefixes
    in capitals, which `Req-1` only matches so."""
    if all(re.match(pattern, i, parse_flags(flags)) for i in ids):
        return flags
    return "|".join(f for f in (flags, "IGNORECASE") if f)


def _set_pattern(data: dict[str, Any], layout: dict[str, Any], ids: Sequence[str]) -> None:
    """Give the layout a pattern that matches every one of `ids`, unless the one
    it has does."""
    flags = str(layout.get("id_flags", data.get("id_flags", "")))
    current = re.compile(
        layout.get("id_pattern", data["id_pattern"]), re.IGNORECASE if "IGNORECASE" in flags.upper() else 0
    )
    unique = list(dict.fromkeys(ids))
    if unique and all(current.match(i) for i in unique):
        return
    built = _pattern(unique, _width_in(data, unique))
    flags = _flags_for(built.pattern, flags, unique)
    missing = [i for i in unique if not re.match(built.pattern, i, parse_flags(flags))]
    if not unique or missing:
        raise Refused(
            f"IDs like {', '.join(missing[:3])} can't be read by these rules. Pick another cell." if missing else _NO_IDS
        )
    layout.update(built.settings(flags))


def _set_field(layout: dict[str, Any], field: str, name: str, index: int) -> None:
    """Where the layout finds `id` or `text`: a header put first, else the
    column's number, which replaces that field's headers."""
    headers, column = f"{field}_headers", f"{field}_column"
    if name:
        layout[headers] = [name, *(n for n in layout.get(headers, []) if n.casefold() != name.casefold())]
        layout.pop(column, None)
    else:
        layout.pop(headers, None)
        layout[column] = index + 1


def _new_id() -> str:
    # Never reused, so that one removed and made again is another rule (ADR-0005).
    return f"ly-picked-{uuid.uuid4().hex[:8]}"


@dataclass(frozen=True)
class Correction:
    data: dict[str, Any]
    layout_id: str
    # A layout of its own for this case, leaving the other as it was.
    separate: bool = False


def _correct_card(
    data: dict[str, Any],
    layout: dict[str, Any],
    rows: Sequence[TableRow],
    id_pick: Pick | None,
    text_pick: Pick | None,
    read: Sequence[str],
) -> Correction:
    for field, pick in (("id", id_pick), ("text", text_pick)):
        if pick is None:
            continue
        row = rows[pick.row]
        index = _index(row, pick.column)
        if field == "id":
            _check_is_id(row.cells[index])
        label = " ".join(row.cells[index - 1].split()) if index > 0 else ""
        if not label or looks_like_id(label):
            raise Refused("Pick a value with a label to its left: that label is how it is found on every card.")
        key = f"{field}_labels"
        layout[key] = [label, *(n for n in layout[key] if n.casefold() != label.casefold())]
        if field == "id":
            _set_pattern(data, layout, [*read, row.cells[index]])
    return Correction(data, layout["id"])


def correct(
    data: dict[str, Any],
    documents: Sequence[Document],
    rows: Sequence[TableRow],
    id_pick: Pick | None,
    text_pick: Pick | None,
) -> Correction:
    """The rules with the layout that reads `rows` taking the picked cells."""
    data = copy.deepcopy(data)
    before = engine_of(data)
    now = marked(data, rows)
    layout = next((x for x in data.get("layouts", []) if x["id"] == now.layout_id), None)
    if layout is None:
        raise Refused("No layout reads this table.")
    read = [r.id_text for document in documents for r in document.read(before) if r.rule_id == layout["id"]]
    if layout["kind"] == "card":
        return _correct_card(data, layout, rows, id_pick, text_pick, read)

    id_at = id_pick or now.id
    assert id_at is not None
    id_index = _index(rows[id_at.row], id_at.column)
    text_index = None if text_pick is None else _index(rows[text_pick.row], text_pick.column)
    if text_index == id_index:
        raise Refused("The ID and the text can't be the same cell.")
    changed = copy.deepcopy(layout)
    if id_pick is not None:
        _check_is_id(rows[id_pick.row].cells[id_index])
    picked: list[tuple[str, str, int]] = []
    if id_pick is not None:
        picked.append(("id", _name_over(rows, id_pick.column, id_at.column), id_index))
    if text_pick is not None:
        assert text_index is not None
        picked.append(("text", _name_over(rows, text_pick.column, id_at.column), text_index))
    for field, name, index in picked:
        _set_field(changed, field, name, index)
    if id_pick is not None:
        ids = _id_cells(rows, id_pick.column)
        if not ids:
            raise Refused(_NO_IDS)
        _set_pattern(data, changed, [*read, *ids])

    # Without its header list the layout would take any table with the other
    # header, so a column with no header gets a layout of its own when the
    # layout reads other tables by that list.
    drops = [field for field, name, _ in picked if not name and layout.get(f"{field}_headers")]
    changed["name"] = layout_name(changed)
    in_place = {**data, "layouts": [changed if x["id"] == layout["id"] else x for x in data["layouts"]]}
    if drops and (
        _reads_other_tables(before, layout["id"], documents, rows)
        or _other_tables_differ(before, engine_of(in_place), documents, rows)
    ):
        return _separate(data, layout, changed, documents, rows, id_at.column)
    return Correction(in_place, layout["id"])


def _same_shape(rows: Sequence[TableRow], other: Sequence[TableRow]) -> bool:
    return bool(rows and other) and rows[0].cells == other[0].cells


def _reads_other_tables(
    engine: RuleEngine, layout_id: str, documents: Sequence[Document], rows: Sequence[TableRow]
) -> bool:
    for document in documents:
        for _, other in document.tables:
            found = engine.requirements_in(other, document.memo)
            if found and found[0].rule_id == layout_id and not _same_shape(rows, other):
                return True
    return False


def _separate(
    data: dict[str, Any],
    layout: dict[str, Any],
    changed: dict[str, Any],
    documents: Sequence[Document],
    rows: Sequence[TableRow],
    id_column: int,
) -> Correction:
    """`changed` as a layout of its own, tried before the one it came from, if
    that leaves every other table read as before."""
    before = engine_of(data)
    own = {**changed, "id": _new_id()}
    header = _name_over(rows, id_column, id_column)
    if header:
        own["id_headers"] = [header]
        own.pop("id_column", None)
    own["name"] = layout_name(own)
    at = data["layouts"].index(layout)
    data["layouts"] = [*data["layouts"][:at], own, *data["layouts"][at:]]
    if _other_tables_differ(before, engine_of(data), documents, rows):
        raise Refused(
            "That column has no header, so picking it would also change what is read from other tables. "
            "Nothing was changed: give the column a header in the document, or pick another cell."
        )
    return Correction(data, own["id"], separate=True)


def _other_tables_differ(
    before: RuleEngine, after: RuleEngine, documents: Sequence[Document], rows: Sequence[TableRow]
) -> bool:
    """Whether any table but those headed like `rows` is read differently."""
    return any(
        _rows_read(before, other, document.memo) != _rows_read(after, other, document.memo)
        for document in documents
        for _, other in document.tables
        if not _same_shape(rows, other)
    )


def _rows_read(engine: RuleEngine, rows: Sequence[TableRow], memo: Memo) -> list[tuple[str, str]]:
    return [(r.req_id, r.body) for r in engine.requirements_in(rows, memo) or ()]


@dataclass(frozen=True)
class OtherPrefix:
    """A prefix, other than the picked table's, of unread tables with the same
    headers: added to the pattern only if asked for."""

    prefix: str
    count: int
    example: str
    included: bool = False


def add_layout(
    data: dict[str, Any],
    documents: Sequence[Document],
    rows: Sequence[TableRow],
    id_pick: Pick,
    text_pick: Pick,
    prefixes: Sequence[str] = (),
) -> tuple[Correction, list[OtherPrefix]]:
    """A new table layout, tried last, for the picked table's headers and ID
    prefixes, plus the `prefixes` asked for from other unread tables with those
    headers. Also lists the prefixes those have."""
    data = copy.deepcopy(data)
    id_index = _index(rows[id_pick.row], id_pick.column)
    text_index = _index(rows[text_pick.row], text_pick.column)
    if id_index == text_index:
        raise Refused("The ID and the text can't be the same cell.")
    _check_is_id(rows[id_pick.row].cells[id_index])
    ids = _id_cells(rows, id_pick.column)
    id_name = _name_over(rows, id_pick.column, id_pick.column)
    text_name = _name_over(rows, text_pick.column, id_pick.column)

    layout: dict[str, Any] = {"id": _new_id(), "kind": "table"}
    _set_field(layout, "id", id_name, id_index)
    _set_field(layout, "text", text_name, text_index)
    layout["name"] = layout_name(layout)

    engine = engine_of(data)
    own = {family(i) for i in ids}
    others: dict[str, list[str]] = {}
    spec = TableLayout(
        id="",
        name="",
        id_pattern="",
        id_headers=tuple(layout.get("id_headers", ())),
        text_headers=tuple(layout.get("text_headers", ())),
        id_column=layout.get("id_column"),
        text_column=layout.get("text_column"),
    )
    if id_name or text_name:
        for document in documents:
            for _, other in document.tables:
                header = None if engine.requirements_in(other, document.memo) else header_row(spec, other)
                if header is None:
                    continue
                first, id_grid, _ = header
                for row in other[first:]:
                    # The header may stand over another column than in the picked table.
                    at = id_index_of(spec, row, id_grid)
                    cell = "" if at is None else row.cells[at]
                    if looks_like_id(cell) and family(cell) not in own:
                        others.setdefault(family(cell), []).append(cell)
    wanted = [*ids, *(cell for prefix in prefixes for cell in others.get(prefix, []))]
    built = _pattern(list(dict.fromkeys(wanted)), _width_in(data, wanted))
    layout.update(built.settings(_flags_for(built.pattern, str(data.get("id_flags", "")), wanted)))
    data["layouts"] = [*data.get("layouts", []), layout]
    listed = [OtherPrefix(p, len(found), found[0], p in prefixes) for p, found in sorted(others.items())]
    return Correction(data, layout["id"]), listed


# A pattern from example IDs ---------------------------------------------------


@dataclass(frozen=True)
class Written:
    """An example ID as a run writes it: before (None if it isn't read) and after."""

    example: str
    before: str | None
    after: str


@dataclass(frozen=True)
class IdPattern:
    id_pattern: str
    id_format: str
    id_flags: str
    examples: tuple[Written, ...]


def id_pattern_from(data: dict[str, Any], layout_id: str, examples: Sequence[str]) -> IdPattern:
    """What the layout's ID settings would be if written for `examples`, by the
    suggester's own builder, and how that changes the way they are written."""
    wanted = list(dict.fromkeys(e.strip() for e in examples if e.strip()))
    if not wanted:
        raise Refused("Type at least one ID, such as REQ-1.")
    for example in wanted:
        if not looks_like_id(example):
            raise Refused(f'"{example[:40]}" doesn\'t look like an ID. Type IDs as they are written in your documents.')
    spec = next((x for x in rule_file_from_dict(data).layouts if x.id == layout_id), None)
    if spec is None:
        raise Refused("That layout is no longer in the rules.")
    built = _pattern(wanted, _width_in(data, wanted))
    flags = _flags_for(built.pattern, spec.id_flags, wanted)
    after_re = re.compile(built.pattern, parse_flags(flags))
    before_re = re.compile(spec.id_pattern, parse_flags(spec.id_flags))
    written = []
    for example in wanted:
        after = after_re.match(example)
        if after is None:
            raise Refused(f'IDs like "{example}" can\'t be read this way. Type IDs written as they are in your documents.')
        before = before_re.match(example)
        written.append(
            Written(
                example,
                None if before is None else written_id(before, spec.id_format),
                written_id(after, built.id_format),
            )
        )
    return IdPattern(built.pattern, built.id_format, flags, tuple(written))


def check_pattern(data: dict[str, Any], layout_id: str, pattern: str) -> None:
    """Refuse a hand-typed pattern a run would fail on, with the layout's way of
    writing IDs."""
    spec = next((x for x in rule_file_from_dict(data).layouts if x.id == layout_id), None)
    if spec is None:
        raise Refused("That layout is no longer in the rules.")
    try:
        compiled = re.compile(pattern, parse_flags(spec.id_flags))
    except re.error as exc:
        raise Refused(f"This isn't a pattern that can be read: {exc.msg}.") from exc
    fields = [(name, form) for _, name, form, _ in string.Formatter().parse(spec.id_format) if name is not None]
    missing = [name for name, _ in fields if name and not name.isdecimal() and name not in compiled.groupindex]
    if missing:
        parts = " and ".join(f"(?P<{name}>...)" for name in missing)
        raise Refused(f"This layout writes IDs as {spec.id_format}, so the pattern needs {parts}.")
    numbered = any(form and form.endswith("d") for name, form in fields if not name or name.isdecimal())
    if numbered and not compiled.groups:
        raise Refused(f"This layout writes IDs as {spec.id_format}, so put brackets around the number: (\\d+).")


# What changes ----------------------------------------------------------------


@dataclass(frozen=True)
class Read:
    document: str
    req_id: str
    text: str


@dataclass(frozen=True)
class Changes:
    """What a run would write differently, by requirement."""

    gained: tuple[Read, ...]
    lost: tuple[Read, ...]
    # (before, after): another text, or the same text under another ID.
    changed: tuple[tuple[Read, Read], ...]
    # Requirements read after, by document.
    total: int


def _written(engine: RuleEngine, document: Document) -> dict[str, str]:
    """ID to text of each requirement a run would write for the document."""
    kept, _ = engine.kept(document.read(engine), document.name)
    return {requirement.req_id: requirement.body for requirement in kept.values()}


def changes(before: dict[str, Any], after: dict[str, Any], documents: Sequence[Document]) -> Changes:
    old_engine, new_engine = engine_of(before), engine_of(after)
    gained: list[Read] = []
    lost: list[Read] = []
    changed: list[tuple[Read, Read]] = []
    total = 0
    for document in documents:
        old, new = _written(old_engine, document), _written(new_engine, document)
        total += len(new)
        changed += [
            (Read(document.name, i, old[i]), Read(document.name, i, new[i]))
            for i in old
            if i in new and old[i] != new[i]
        ]
        added = [i for i in new if i not in old]
        for req_id in (i for i in old if i not in new):
            same = next((i for i in added if old[req_id] and new[i] == old[req_id]), None)
            if same is None:
                lost.append(Read(document.name, req_id, old[req_id]))
            else:
                added.remove(same)
                changed.append((Read(document.name, req_id, old[req_id]), Read(document.name, same, new[same])))
        gained += [Read(document.name, i, new[i]) for i in added]
    return Changes(tuple(gained), tuple(lost), tuple(changed), total)
