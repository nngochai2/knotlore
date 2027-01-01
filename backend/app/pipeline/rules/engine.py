"""Docx rule engine (spec §4.1, §7; ADR-0001, ADR-0002, ADR-0006, ADR-0049).

Applies a loaded `RuleFile` (`pipeline/rules/schema.py`) against the
paragraphs and table rows already pulled from a docx file by
`pipeline/sources/docx.py` (which owns all python-docx-specific
table/paragraph walking), producing
`Entity`/`Relationship` instances tagged `origin: extracted` with the
producing `rule_id` (spec §5).

Row matching, id formatting, title extraction, category-signal inference,
and named extractions are ported from NAA's `DocxRuleParser`
(`NAA/webapp/src/docx_generic_parser.py`, ADR-0001). Only the generic
single `parent_node_id` link is kept — not NAA's project-specific
`Flow -> UseCase -> Document` hierarchy (ADR-0006).
"""

from __future__ import annotations

import importlib
import re
import string
import unicodedata
from collections.abc import Mapping, Sequence
from functools import lru_cache
from typing import Any
from dataclasses import dataclass, field, replace

from app.pipeline.rules.prefilter import may_start
from app.pipeline.rules.schema import (
    CardLayout,
    HeadingLayout,
    Layout,
    ParagraphLayout,
    RuleFile,
    TableLayout,
)
from app.pipeline.sources.ids import entry_id
from app.pipeline.types import Entity, Relationship

_kg_schema = importlib.import_module("kg-schema")

# There is exactly one id-matching rule per rule file, so a fixed string
# identifies it as the producing rule_id (spec §5) — the same convention
# ObsidianSourceAdapter uses for its own single-path classifications
# ("tag-folder", "default").
ROW_MATCH_RULE_ID = "id-pattern-match"


def parse_flags(flags: str) -> int:
    """Rule-file regex flags (`"IGNORECASE|MULTILINE"`) as `re` flags."""
    result = 0
    for token in flags.upper().split("|"):
        token = token.strip()
        if token == "IGNORECASE":
            result |= re.IGNORECASE
        elif token == "MULTILINE":
            result |= re.MULTILINE
        elif token == "DOTALL":
            result |= re.DOTALL
    return result


def format_requirement_id(match: re.Match[str], id_format: str) -> str:
    """Normalise a matched requirement ID. A format that names groups, such as
    `{prefix}-{number:02d}`, is filled from the pattern's named groups, `number`
    as an integer (ADR-0049). Otherwise `id_format` applies to the first group
    as an integer (`BR{:02d}`), else to the whole match. An ID that can't be
    written so stays as found. Shared by every source that recognises
    requirement IDs, so the same ID always normalises to the same `req_id`
    (ADR-0036)."""
    named = _named_fields(id_format)
    if named:
        parts: dict[str, object] = dict(match.groupdict())
        # A part the ID doesn't have, such as an optional prefix.
        if any(name in parts and parts[name] is None for name in named):
            return match.group(0)
        number = parts.get("number")
        if isinstance(number, str) and number.isdecimal():
            parts["number"] = int(number)
        try:
            return id_format.format(**parts)
        except ValueError:
            return match.group(0)
    try:
        first = match.group(1)
        # An optional group the ID doesn't have.
        if first is None:
            return match.group(0)
        return id_format.format(int(first))
    except (IndexError, ValueError):
        return id_format.format(match.group(0))


def written_id(match: re.Match[str], id_format: str) -> str:
    """`format_requirement_id` for reporting on what wasn't read, which must
    not fail a document over an ID it only mentions."""
    try:
        return format_requirement_id(match, id_format)
    except (ValueError, IndexError, KeyError):
        return match.group(0)


def _named_fields(id_format: str) -> tuple[str, ...]:
    fields = (name for _, name, _, _ in string.Formatter().parse(id_format))
    return tuple(name for name in fields if name and not name.isdecimal())


@dataclass(frozen=True)
class TableRow:
    """One table row's cell texts in column order: empty cells are kept, and a
    merged cell appears once.

    `keys` says which underlying cell each one is, so that rows sharing a
    vertically merged cell can be told from rows with equal text. `columns` is
    the cell at each grid column, which is what a header names; without it,
    the cells are one column each."""

    cells: tuple[str, ...]
    keys: tuple[object, ...] = ()
    columns: tuple[tuple[int, int], ...] = ()

    def cell_at(self, column: int) -> int | None:
        """The index of the cell at a grid column."""
        if not self.columns:
            return column if column < len(self.cells) else None
        return dict(self.columns).get(column)

    def key_of(self, index: int) -> object:
        return self.keys[index] if index < len(self.keys) else None


@dataclass(frozen=True)
class Line:
    """A paragraph of the document's body. `level` is a heading's outline
    level, 0 the highest, and None for any other paragraph."""

    text: str
    level: int | None = None


# What a document's body is made of: paragraphs, and tables as their rows.
Block = Line | Sequence[TableRow]


@dataclass(frozen=True)
class Requirement:
    """A requirement as one layout read it."""

    req_id: str
    body: str
    # The ID as written: the title of a requirement with no text.
    id_text: str
    # The layout's place in the list, which decides between repeated IDs.
    rank: int
    rule_id: str
    # Of a requirement that takes the paragraphs below: what its own line says
    # after the ID, which alone can title it.
    own_line: str | None = None


@dataclass(frozen=True)
class Reading:
    """What was read from a document's body."""

    requirements: tuple[Requirement, ...]
    # The places of the blocks it was read from, which are not context.
    used: frozenset[int]
    # Of those, the paragraphs that start a requirement, and the tables read,
    # each with the `rule_id` of what read it.
    started: frozenset[int] = frozenset()
    claimed: Mapping[int, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Extracted:
    entities: tuple[Entity, ...]
    relationships: tuple[Relationship, ...]
    # IDs read more than once, of which one requirement was kept.
    repeated: tuple[str, ...] = ()


@dataclass(frozen=True)
class CompiledLayout:
    """A `Layout` with its pattern compiled and its place in the list."""

    spec: Layout
    id_re: re.Pattern[str]
    rank: int

    def requirement(self, match: re.Match[str], body: str, id_text: str) -> Requirement:
        return Requirement(
            req_id=format_requirement_id(match, self.spec.id_format),
            body=body,
            id_text=id_text,
            rank=self.rank,
            rule_id=self.spec.id,
        )


def _compiled(spec: Layout, rank: int) -> CompiledLayout:
    return CompiledLayout(spec, re.compile(spec.id_pattern, parse_flags(spec.id_flags)), rank)


# Typed before an ID, a bullet is the list item's marker and not part of it.
_BULLET = re.compile(r"(?:[•◦▪▫‣⁃∙●○■□◆◇➢➤►]\s*|[-*–]\s+)")
# What stands between an ID and its text. Glued to the ID any of these is
# dropped; further on, only one that stands alone, so that "-5" and ".NET"
# keep theirs. Opening brackets and quotes belong to the text.
_SEPARATORS = r":：;,.\-‐‑‒–—―·•|、。"
AFTER_ID = re.compile(rf"[{_SEPARATORS})\]}}）］】｝]*(?:\s+(?:[{_SEPARATORS}]+(?=\s|$))?)*")


# A dot or hyphen before a digit: the ID goes on. A dash separates.
_ID_GOES_ON = re.compile(r"(?:[.\-\u2010\u2011]\d[^\W_]*)+")


def _ranked(requirement: Requirement, rank: int) -> Requirement:
    return requirement if requirement.rank == rank else replace(requirement, rank=rank)


def leading_id(id_re: re.Pattern[str], text: str, cut: bool = False) -> re.Match[str] | None:
    """The longest match from the start of `text` that ends where a space or
    punctuation mark does, or with the text (ADR-0049). It doesn't end before a
    dot or hyphen and a digit, unless `cut` says it may."""
    # Most lines start with no ID, which this tells without trying each end.
    if not may_start(id_re, text):
        return None
    for end in range(len(text), 0, -1):
        if end < len(text) and not (text[end].isspace() or unicodedata.category(text[end]).startswith("P")):
            continue
        if not cut and _ID_GOES_ON.match(text, end):
            continue
        # `endpos` lets a pattern written for a whole cell (`…$`) match.
        match = id_re.match(text, 0, end)
        if match and match.end() == end:
            return match
    return None


# A folder has few distinct header texts and compares them millions of times (#184).
@lru_cache(maxsize=4096)
def _header_name(text: str) -> str:
    return " ".join(text.split()).casefold()


def column_named(row: TableRow, names: tuple[str, ...]) -> int | None:
    """The grid column of the cell called by the earliest of `names` in it."""
    columns = row.columns or tuple((i, i) for i in range(len(row.cells)))
    for name in names:
        wanted = _header_name(name)
        for column, index in columns:
            if _header_name(row.cells[index]) == wanted:
                return column
    return None


def id_at_start(id_re: re.Pattern[str], text: str, cut: bool = False) -> tuple[re.Match[str], str] | None:
    """The ID a paragraph starts with, and the text it was matched in: without
    the typed bullet before it, if it has one."""
    match = leading_id(id_re, text, cut)
    bullet = _BULLET.match(text)
    if match is None and bullet:
        text = text[bullet.end() :]
        match = leading_id(id_re, text, cut)
    return None if match is None else (match, text)


def cut_id(id_re: re.Pattern[str], text: str) -> str | None:
    """The whole ID of a paragraph whose start only a part of matches the
    pattern, such as `FR-1.2` where the pattern stops at `FR-1`."""
    found = id_at_start(id_re, text, cut=True)
    if found is None:
        return None
    match, text = found
    rest = _ID_GOES_ON.match(text, match.end())
    return None if rest is None else text[match.start() : rest.end()]


def header_row(table: TableLayout, rows: Sequence[TableRow]) -> tuple[int, int | None, int | None] | None:
    """(how many rows come before the data, the ID's grid column, the text's),
    a column being None where no header names it. None if the table lacks the
    headers the layout names."""
    if not (table.id_headers or table.text_headers):
        return 0, None, None
    # The header row is the first with a name from each list given.
    for at, row in enumerate(rows):
        id_grid = column_named(row, table.id_headers) if table.id_headers else None
        text_grid = column_named(row, table.text_headers) if table.text_headers else None
        if (id_grid is not None or not table.id_headers) and (text_grid is not None or not table.text_headers):
            return at + 1, id_grid, text_grid
    return None


def id_index(table: TableLayout, row: TableRow, id_grid: int | None) -> int | None:
    """Which of the row's cells the layout reads the ID from."""
    at = row.cell_at(id_grid) if id_grid is not None else (table.id_column or 1) - 1
    return at if at is not None and at < len(row.cells) else None


def cells_beside(rows: Sequence[TableRow], labels: tuple[str, ...]) -> list[str]:
    """What stands after a label of a card: the cell after each cell called by
    one of `labels`, those of the earliest name first."""
    found: list[str] = []
    for label in labels:
        wanted = _header_name(label)
        for row in rows:
            found.extend(
                value.strip() for name, value in zip(row.cells, row.cells[1:]) if _header_name(name) == wanted
            )
    return found


_UNKNOWN: Any = object()


class Memo:
    """What one document's paragraphs and tables gave under each layout, for
    reading it again under rules that differ in a layout or two (#184).

    A layout's result depends only on the layout and on what it reads, not on
    where it stands among the others, so it is kept by the layout and given
    that layout's rank. Belongs to one document: tables are told apart by which
    object they are."""

    def __init__(self) -> None:
        self.lines: dict[tuple[tuple[Layout, ...], str, int | None], tuple[int, Requirement] | None] = {}
        self.tables: dict[tuple[Layout, int], tuple[Requirement, ...]] = {}

    def trim(self, size: int = 100_000) -> None:
        if len(self.lines) > size:
            self.lines.clear()
        if len(self.tables) > size:
            self.tables.clear()


class RuleEngine:
    """Compiles a `RuleFile`'s patterns once (construction), then reads a
    document's body (`read`) and turns what it holds into entities
    (`build`)."""

    def __init__(self, rule_file: RuleFile) -> None:
        if rule_file.node_label not in _kg_schema.ENTITY_TYPES:
            raise ValueError(
                f"rule file {rule_file.name!r} maps to node_label "
                f"{rule_file.node_label!r}, which is not a kg-schema entity "
                "type (ADR-0002) — add it via a schema-version bump first"
            )

        self._rule_file = rule_file
        self._id_re = re.compile(rule_file.id_pattern, parse_flags(rule_file.id_flags))
        layouts = tuple(_compiled(layout, rank) for rank, layout in enumerate(rule_file.layouts))
        self.layouts = layouts
        self._table_layouts = tuple(x for x in layouts if isinstance(x.spec, TableLayout | CardLayout))
        self._heading_layouts = tuple(x for x in layouts if isinstance(x.spec, HeadingLayout))
        self._paragraph_layouts = tuple(x for x in layouts if isinstance(x.spec, ParagraphLayout))
        self._has_layouts = bool(layouts)
        # A rule file without layouts reads the first column.
        first_column = TableLayout(
            id=ROW_MATCH_RULE_ID,
            name="",
            id_pattern=rule_file.id_pattern,
            id_format=rule_file.id_format,
            id_flags=rule_file.id_flags,
        )
        self._first_column = first_column
        self._first_cell_layout = CompiledLayout(first_column, self._id_re, rank=0)
        self._category_signals: list[tuple[re.Pattern[str], str]] = [
            (re.compile(s.pattern, parse_flags(s.flags)), s.name) for s in rule_file.category_signals
        ]
        self._named_extractions = [
            (re.compile(e.pattern, parse_flags(e.flags)), e) for e in rule_file.named_extractions
        ]

    def id_match(self, cell: str) -> re.Match[str] | None:
        """A match of the rule file's own pattern."""
        return self._id_re.match(cell)

    def row_matches_id(self, first_cell: str) -> bool:
        return self.id_match(first_cell) is not None

    @property
    def reads_paragraphs(self) -> bool:
        return bool(self._heading_layouts or self._paragraph_layouts)

    def read(self, blocks: Sequence[Block], memo: Memo | None = None) -> Reading:
        """The requirements of a document's body, in reading order.

        A requirement that reads on, or a heading's, takes the paragraphs
        below it up to the next requirement, or the next heading: any for a
        paragraph's, one of the same or a higher level for a heading's. Tables
        in between are not part of its text."""
        found: list[Requirement] = []
        used: set[int] = set()
        started_at: set[int] = set()
        claimed: dict[int, str] = {}
        # The requirement still taking paragraphs: its text so far, and its
        # heading level if it is a heading's.
        parts: list[str] | None = None
        level: int | None = None

        def close() -> None:
            nonlocal parts
            if parts is not None:
                found[-1] = replace(found[-1], body="\n".join(filter(None, parts)))
                parts = None

        for at, block in enumerate(blocks):
            if not isinstance(block, Line):
                in_table = self.requirements_in(block, memo)
                if in_table is None:
                    continue
                used.add(at)
                claimed[at] = in_table[0].rule_id if in_table else ROW_MATCH_RULE_ID
                if in_table:
                    close()
                    found.extend(in_table)
                continue
            text = block.text.strip()
            started = self._requirement_starting(Line(text, block.level), memo) if text else None
            if started is not None:
                close()
                found.append(started)
                used.add(at)
                started_at.add(at)
                if started.own_line is not None:
                    parts, level = [started.body], block.level
            elif parts is not None:
                # An empty paragraph with an outline level is a heading too.
                if block.level is not None and (level is None or block.level <= level):
                    close()
                elif text:
                    parts.append(text)
                    used.add(at)
        close()
        return Reading(tuple(found), frozenset(used), frozenset(started_at), claimed)

    def _requirement_starting(self, line: Line, memo: Memo | None = None) -> Requirement | None:
        """The requirement the paragraph starts, by the first layout of its
        sort that finds an ID there."""
        layouts = self._paragraph_layouts if line.level is None else self._heading_layouts
        if memo is None:
            found = self._starting_among(layouts, line)
        else:
            key = (tuple(layout.spec for layout in layouts), line.text, line.level)
            # Looked up once: another request may trim the memo meanwhile.
            if (found := memo.lines.get(key, _UNKNOWN)) is _UNKNOWN:
                found = memo.lines[key] = self._starting_among(layouts, line)
        if found is None:
            return None
        at, requirement = found
        return _ranked(requirement, layouts[at].rank)

    def _starting_among(self, layouts: tuple[CompiledLayout, ...], line: Line) -> tuple[int, Requirement] | None:
        for at, layout in enumerate(layouts):
            found = id_at_start(layout.id_re, line.text)
            if found is None:
                continue
            match, text = found
            after = AFTER_ID.match(text, match.end())
            body = text[after.end() if after else match.end() :].strip()
            requirement = layout.requirement(match, body, match.group(0))
            return at, replace(requirement, own_line=body) if layout.spec.takes_more else requirement
        return None

    def requirements_in(self, rows: Sequence[TableRow], memo: Memo | None = None) -> tuple[Requirement, ...] | None:
        """What the table holds, or None if it isn't one to read.

        With layouts, the first table or card layout that reads at least one
        requirement from the table reads all of it. Without, any table with an
        ID in a first cell is read, from its first column."""
        if not self._has_layouts:
            if not any(row.cells and self.row_matches_id(row.cells[0]) for row in rows):
                return None
            return self._read_rows(self._first_cell_layout, self._first_column, rows)
        for layout in self._table_layouts:
            if memo is None:
                found = self._read_table(layout, rows)
            else:
                key = (layout.spec, id(rows))
                if (known := memo.tables.get(key)) is None:
                    known = memo.tables[key] = self._read_table(layout, rows)
                found = known
            if found:
                return tuple(_ranked(requirement, layout.rank) for requirement in found)
        return None

    def _read_table(self, layout: CompiledLayout, rows: Sequence[TableRow]) -> tuple[Requirement, ...]:
        spec = layout.spec
        if isinstance(spec, CardLayout):
            return self._read_card(layout, spec, rows)
        assert isinstance(spec, TableLayout)
        return self._read_rows(layout, spec, rows)

    def _read_card(self, layout: CompiledLayout, card: CardLayout, rows: Sequence[TableRow]) -> tuple[Requirement, ...]:
        ids = cells_beside(rows, card.id_labels)
        texts = cells_beside(rows, card.text_labels)
        if not texts:
            return ()
        for cell in ids:
            match = layout.id_re.match(cell)
            if match:
                return (layout.requirement(match, texts[0], cell),)
        return ()

    def _read_rows(self, layout: CompiledLayout, table: TableLayout, rows: Sequence[TableRow]) -> tuple[Requirement, ...]:
        header = header_row(table, rows)
        if header is None:
            return ()
        first, id_grid, text_grid = header
        rows = rows[first:]

        names_text = bool(table.text_headers) or table.text_column is not None
        found: list[Requirement] = []
        # Of the last requirement: its ID cell, and the text cells joined so far.
        last_id_cell: object = None
        joined: list[object] = []
        for row in rows:
            at_id = id_index(table, row, id_grid)
            if at_id is None:
                continue
            match = layout.id_re.match(row.cells[at_id])
            if not match:
                continue

            at_text: int | None
            if text_grid is not None:
                at_text = row.cell_at(text_grid)
            elif table.text_column is not None:
                at_text = table.text_column - 1
            else:
                at_text = at_id + 1
            # A row merged across the ID and text columns is a note or a
            # section title, as a row of one cell is without layouts.
            if at_text == at_id or (len(row.cells) == 1 and len(row.columns) > 1):
                continue
            if at_text is not None and at_text >= len(row.cells):
                at_text = None
            if at_text is None and not names_text:
                continue
            body = row.cells[at_text].strip() if at_text is not None else ""
            text_cell = row.key_of(at_text) if at_text is not None else None

            id_cell = row.key_of(at_id)
            if id_cell is not None and id_cell is last_id_cell:
                # One merged ID cell down several rows is one requirement (#189).
                if body and not any(text_cell is seen for seen in joined):
                    previous = found[-1]
                    found[-1] = replace(previous, body=f"{previous.body}\n{body}".lstrip("\n"))
                    joined.append(text_cell)
                continue

            last_id_cell, joined = id_cell, [text_cell] if body else []
            found.append(layout.requirement(match, body, row.cells[at_id]))
        return tuple(found)

    def apply(
        self,
        rows: list[TableRow],
        doc_id: str,
        source_file: str,
        parent_node_id: str | None = None,
        parent_rel_type: str = _kg_schema.DEFAULT_RELATIONSHIP_TYPE,
    ) -> tuple[tuple[Entity, ...], tuple[Relationship, ...]]:
        """`requirements_in` and `build` for one table."""
        extracted = self.build(
            self.requirements_in(rows) or (), doc_id, source_file, parent_node_id, parent_rel_type
        )
        return extracted.entities, extracted.relationships

    def kept(self, requirements: Sequence[Requirement], doc_id: str) -> tuple[dict[str, Requirement], tuple[str, ...]]:
        """The requirements a run writes, by node id, and the IDs read more
        than once: of those the earliest layout's is kept, and of one layout's
        the last (ADR-0049)."""
        kept: dict[str, Requirement] = {}
        repeated: dict[str, None] = {}
        for requirement in requirements:
            node_id = entry_id(self._rule_file.node_label, doc_id, requirement.req_id)
            other = kept.get(node_id)
            if other is not None:
                repeated[requirement.req_id] = None
                if requirement.rank > other.rank:
                    continue
            kept[node_id] = requirement
        return kept, tuple(repeated)

    def build(
        self,
        requirements: Sequence[Requirement],
        doc_id: str,
        source_file: str,
        parent_node_id: str | None = None,
        parent_rel_type: str = _kg_schema.DEFAULT_RELATIONSHIP_TYPE,
    ) -> Extracted:
        """One `Entity` per requirement of a document, given in reading order,
        plus one optional `parent_node_id -> item` `Relationship` for each
        when a parent is supplied (the generic parent-link mechanism,
        ADR-0006).

        An ID read more than once is one node: the earliest layout's is kept,
        and of one layout's the last (ADR-0049)."""
        kept, repeated = self.kept(requirements, doc_id)
        entities = tuple(
            self._entity(node_id, requirement, source_file) for node_id, requirement in kept.items()
        )
        relationships: tuple[Relationship, ...] = ()
        if parent_node_id is not None:
            relationships = tuple(
                Relationship(
                    from_id=parent_node_id,
                    to_id=entity.id,
                    type=parent_rel_type,
                    origin="extracted",
                    rule_id=entity.rule_id,
                )
                for entity in entities
            )
        return Extracted(entities, relationships, repeated)

    def _entity(self, node_id: str, requirement: Requirement, source_file: str) -> Entity:
        body = requirement.body
        return Entity(
            id=node_id,
            type=self._rule_file.node_label,
            name=self._extract_title(
                body if requirement.own_line is None else requirement.own_line, fallback=requirement.id_text
            ),
            origin="extracted",
            rule_id=requirement.rule_id,
            properties={
                "req_id": requirement.req_id,
                "body": body,
                "source_file": source_file,
                "candidate_categories": self._infer_categories(body),
                "named_extractions": self._run_extractions(body),
            },
        )

    def _extract_title(self, body: str, fallback: str) -> str:
        if self._rule_file.title_from == "first_line":
            lines = [ln.strip() for ln in body.splitlines() if ln.strip()]
            return lines[0] if lines else fallback
        return fallback

    def _infer_categories(self, body: str) -> list[str]:
        return [name for pattern, name in self._category_signals if pattern.search(body)]

    def _run_extractions(self, body: str) -> dict[str, list[str]]:
        result: dict[str, list[str]] = {}
        for pattern, ext in self._named_extractions:
            matches = [m.group(ext.group) for m in pattern.finditer(body)]

            if ext.transform == "uppercase":
                matches = [v.upper() for v in matches]
            elif ext.transform == "lowercase":
                matches = [v.lower() for v in matches]

            if ext.filter == "no_spaces":
                matches = [v for v in matches if " " not in v]

            # sort implies deduplicate; deduplicate alone preserves insertion order
            if ext.sort:
                matches = sorted(set(matches))
            elif ext.deduplicate:
                matches = list(dict.fromkeys(matches))

            result[ext.name] = matches

        return result
