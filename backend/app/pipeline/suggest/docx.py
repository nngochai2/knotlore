"""Suggest a Word rule file from a folder (#153, #183, ADR-0046).

Pure: it is given each document's body as the adapter reads it and reads
nothing itself. `tables.py` reads a table of rows, `cards.py` a table of one
requirement and `lines.py` the headings and paragraphs that start with an ID;
this module groups them into layouts (ADR-0049), writes the ID patterns, and
runs the drafted rules over the sample to say what they read.

A layout is ticked only when its text is named as one of requirements, or its
ID prefix is a familiar one. Every other guess is offered unticked, and
a table that is clearly something else is only listed.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Any

from app.configs.templates import config_template
from app.pipeline.excerpts import clip, in_turn, word_count
from app.pipeline.rules.engine import Block, Line, Requirement, RuleEngine, column_named, header_row
from app.pipeline.rules.schema import TableLayout, rule_file_from_dict
from app.pipeline.suggest.cards import read_card
from app.pipeline.suggest.lines import REPEATED, TOO_FEW, UNFAMILIAR, Entry, Prefix, judge, read_lines
from app.pipeline.suggest.obsidian import DRAFT_NAME
from app.pipeline.suggest.tables import (
    COMMON_PREFIXES,
    ID_MIN_SHARE,
    OTHER_PREFIXES,
    DocxTable,
    Reading,
    Row,
    family,
    header_key,
    read_requirements,
)
from app.pipeline.suggest.types import Finding, Proposal, Sample, Suggestion, apply_suggestion, canonical

__all__ = ["DocxTable", "DocxTables", "suggest_docx"]

# A layout needs this many ID rows in the sample to be ticked.
MIN_ROWS = 2
# And may read this share of its rows from the wrong column at most.
MAX_MISREAD_SHARE = 0.1
_EXAMPLES = 3
_SAMPLES = 5
# Listed after the other unticked layouts (#184): prefixes that usually name
# use cases, user stories, acceptance criteria or messages, and doubts that say
# the IDs are not requirements'.
_ELSEWHERE = OTHER_PREFIXES | {"AC", "MSG", "UC", "US"}
_UNLIKELY = (TOO_FEW, REPEATED)

_SIMPLE_ID = re.compile(r"([A-Za-z]{1,10})([-_.\s‐‑]*)(\d{1,6})")
_PREFIX = re.compile(r"(.*?[A-Za-z][A-Za-z0-9]*?)([-_.\s‐‑]*)\d+(?:[._‐‑-]\d+)*[a-z]?")


@dataclass(frozen=True)
class DocxTables:
    """A Word document: its path relative to the folder, with `/`, its tables,
    and its body: each paragraph, and each table by its number in `tables`."""

    path: str
    tables: tuple[DocxTable, ...]
    body: tuple[Line | int, ...] = ()

    @property
    def blocks(self) -> tuple[Line | int, ...]:
        return self.body or tuple(range(len(self.tables)))

    def read(self, engine: RuleEngine) -> tuple[Requirement, ...]:
        """The requirements the rules read."""
        blocks: list[Block] = [self.tables[b].rows if isinstance(b, int) else b for b in self.blocks]
        return engine.read(blocks).requirements


def _plural(count: int, word: str) -> str:
    return f"{count} {word}" if count == 1 else f"{count} {word}s"


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def _examples(values: Sequence[str]) -> str:
    return ", ".join(f"`{v}`" for v in list(dict.fromkeys(values))[:_EXAMPLES])


# IDs -----------------------------------------------------------------------


@dataclass(frozen=True)
class _Pattern:
    """An `id_pattern` for some IDs, and how to write them."""

    pattern: str
    id_format: str

    def settings(self, flags: str) -> dict[str, str]:
        return {"id_pattern": self.pattern, "id_format": self.id_format, "id_flags": flags}


def _is_simple(req_id: str) -> bool:
    """Letters, a separator and a number, which a format can rewrite."""
    return _SIMPLE_ID.fullmatch(req_id) is not None


def _all_simple(ids: Sequence[str]) -> bool:
    return all(map(_is_simple, ids))


def _width(ids: Sequence[str]) -> int:
    """How wide `ids` write their numbers, at least two."""
    return max([2, *(len(m.group(3)) for i in ids if (m := _SIMPLE_ID.fullmatch(i)))])


def _separator(seen: str) -> str:
    return rf"[-{''.join(c for c in '_.‐‑' if c in seen)}\s]*"


def _numbered_ids(ids: Sequence[str], width: int, digits: str) -> _Pattern:
    """Simple IDs, unanchored, and the format that writes them one way."""
    matches = [m for i in ids if (m := _SIMPLE_ID.fullmatch(i))]
    separator = _separator("".join(m.group(2) for m in matches))
    prefixes = sorted({m.group(1).upper() for m in matches})
    if len(prefixes) == 1:
        return _Pattern(rf"{prefixes[0]}{separator}({digits})", f"{prefixes[0]}{{:0{width}d}}")
    names = "|".join(prefixes)
    return _Pattern(
        rf"(?P<prefix>{names}){separator}(?P<number>{digits})", f"{{prefix}}{{number:0{width}d}}"
    )


def _other_ids(ids: Sequence[str]) -> str:
    """IDs of any other shape, unanchored."""
    matches = [m for i in ids if (m := _PREFIX.fullmatch(i))]
    prefixes = sorted({m.group(1).upper() for m in matches}, key=lambda p: (-len(p), p))
    names = "|".join(re.escape(p) for p in prefixes)
    return rf"(?:{names}){_separator(''.join(ids))}\d+(?:[._‐‑-]\d+)*[a-z]?"


def _pattern(ids: Sequence[str], width: int) -> _Pattern:
    """A pattern matching every one of `ids`. Simple ones are written one way,
    as `id_format` has always done; others stay as written, so that no two
    become one. With both, the others are a branch of their own without the
    number's group, which is how a format leaves an ID as found (#208)."""
    simple = [i for i in ids if _is_simple(i)]
    other = [i for i in ids if not _is_simple(i)]
    if not simple:
        return _Pattern(rf"^{_other_ids(other)}$", "{}")
    if not other:
        numbered = _numbered_ids(simple, width, r"\d+")
        return _Pattern(rf"^{numbered.pattern}$", numbered.id_format)
    # No more digits than a simple ID has, so that a longer number stays as written.
    numbered = _numbered_ids(simple, width, r"\d{1,6}")
    return _Pattern(rf"^(?:{numbered.pattern}|{_other_ids(other)})$", numbered.id_format)


# Grouping ------------------------------------------------------------------


@dataclass
class _Group:
    """Tables one layout can read."""

    tables: list[Reading]
    # Header names, the earliest in a list being used; a column counted from 1
    # where a header says nothing.
    id_names: list[str]
    text_names: list[str]
    id_column: int | None = None
    text_column: int | None = None

    @property
    def rows(self) -> list[Row]:
        return [row for table in self.tables for row in table.rows]

    @property
    def ids(self) -> list[str]:
        return [row.req_id for row in self.rows]

    @property
    def headered(self) -> bool:
        return bool(self.id_names or self.text_names)

    @property
    def kind(self) -> str:
        return self.tables[0].kind

    def layout(self) -> dict[str, Any]:
        columns: dict[str, Any] = {}
        if self.kind == "card":
            return {"id_labels": list(self.id_names), "text_labels": list(self.text_names)}
        if self.id_names:
            columns["id_headers"] = list(self.id_names)
        else:
            columns["id_column"] = self.id_column
        if self.text_names:
            columns["text_headers"] = list(self.text_names)
        else:
            columns["text_column"] = self.text_column
        return columns

    def title(self) -> str:
        ids = " or ".join(f"`{n}`" for n in self.id_names)
        texts = " or ".join(f"`{n}`" for n in self.text_names)
        if self.kind == "card":
            return f"Cards with the ID after {ids} and the text after {texts}"
        id_place = f"under {ids}" if ids else f"in column {self.id_column}"
        text_place = f"under {texts}" if texts else f"in column {self.text_column}"
        return f"Tables with the ID {id_place} and the text {text_place}"

    def slug(self) -> str:
        return _slug(" ".join([*self.id_names, *self.text_names])) or "table"


def _ordered(names: Sequence[str], before: set[tuple[str, str]]) -> list[str] | None:
    """`names` with every pair of `before` in order, otherwise as they are;
    None if the pairs contradict each other."""
    left = list(names)
    ordered: list[str] = []
    while left:
        free = next((n for n in left if not any(b == n and a in left for a, b in before)), None)
        if free is None:
            return None
        left.remove(free)
        ordered.append(free)
    return ordered


def _text_order(tables: Sequence[Reading]) -> list[str] | None:
    """The text headers' order in which each table gets its own column."""
    names: dict[str, str] = {}
    for table in tables:
        names.setdefault(header_key(table.text_name), table.text_name)
    before = {
        (header_key(table.text_name), header_key(other))
        for table in tables
        for other in table.headers
        if header_key(other) in names and header_key(other) != header_key(table.text_name)
    }
    ordered = _ordered(list(names), before)
    return None if ordered is None else [names[key] for key in ordered]


def _group(tables: Sequence[Reading]) -> list[_Group]:
    """One group per way of naming the ID column, the text column's names
    gathered into it, and groups that name the text alike then joined."""
    buckets: dict[tuple[str, str], list[Reading]] = defaultdict(list)
    for table in sorted(tables, key=lambda t: (-len(t.rows), t.document, t.position)):
        ids = header_key(table.id_name) if table.id_name else f"#{table.id_index}"
        texts = "" if table.text_name else f"#{table.text_index}"
        buckets[(ids, texts)].append(table)

    groups: list[_Group] = []
    for key in sorted(buckets):
        parts: list[list[Reading]] = []
        for table in buckets[key]:
            for part in parts:
                if not table.text_name or _text_order([*part, table]) is not None:
                    part.append(table)
                    break
            else:
                parts.append([table])
        for part in parts:
            first = part[0]
            groups.append(
                _Group(
                    tables=part,
                    id_names=[first.id_name] if first.id_name else [],
                    text_names=(_text_order(part) or []) if first.text_name else [],
                    id_column=None if first.id_name else first.id_index + 1,
                    text_column=None if first.text_name else first.text_index + 1,
                )
            )

    joined: list[_Group] = []
    for group in sorted(groups, key=lambda g: (-len(g.rows), g.title())):
        for other in joined:
            if not (group.id_names and group.text_names and other.id_names and other.text_names):
                continue
            if {header_key(n) for n in group.text_names} != {header_key(n) for n in other.text_names}:
                continue
            order = _text_order([*other.tables, *group.tables])
            if order is None:
                continue
            other.tables += group.tables
            other.text_names = order
            other.id_names += [n for n in group.id_names if n not in other.id_names]
            break
        else:
            joined.append(group)
    return joined


def _claims(group: _Group, table: Reading) -> bool:
    """Whether the group's headers would take `table` from another layout,
    and read a different column of it."""
    columns = TableLayout(
        id="", name="", id_pattern="", id_headers=tuple(group.id_names), text_headers=tuple(group.text_names)
    )
    found = header_row(columns, table.table.rows)
    if found is None:
        return False
    header = table.table.rows[found[0] - 1]
    return bool(table.text_name) and found[2] != column_named(header, (table.text_name,))


def _in_order(groups: Sequence[_Group]) -> list[_Group]:
    """The order the layouts are tried in: by header before by position, and
    a layout before one that would take its tables."""
    ordered = sorted(groups, key=lambda g: (not g.headered, -len(g.rows), g.title()))
    headered = [i for i, g in enumerate(ordered) if g.headered]
    keys = [str(i) for i in range(len(ordered))]
    before = {
        (str(i), str(j))
        for i in headered
        for j in headered
        if i != j and any(_claims(ordered[j], table) for table in ordered[i].tables)
    }
    better = _ordered(keys, before)
    return ordered if better is None else [ordered[int(i)] for i in better]


# Trying the draft ----------------------------------------------------------


@dataclass
class _Result:
    """What a drafted layout did with its group's tables."""

    read: int = 0
    documents: int = 0
    unread: tuple[str, ...] = ()
    misread: tuple[str, ...] = ()
    # (document, requirement) of each one read.
    found: tuple[tuple[str, Requirement], ...] = ()


def _taken(engine: RuleEngine, tables: Sequence[Reading]) -> Counter[str]:
    """By layout, the rows it reads from the wrong column of `tables`, which
    aren't its own: their headers are the same, so it takes them."""
    taken: Counter[str] = Counter()
    for table in tables:
        texts = {row.req_id: row.text for row in table.rows}
        for found in engine.requirements_in(table.table.rows) or ():
            if found.id_text in texts and texts[found.id_text] not in found.body:
                taken[found.rule_id] += 1
    return taken


def _try(draft: dict[str, Any], groups: Sequence[_Group]) -> list[_Result]:
    """Run the drafted rules on each group's tables, as a run would."""
    engine = RuleEngine(rule_file_from_dict(draft))
    results = []
    for group in groups:
        read, unread, misread, documents = 0, [], [], set()
        got: list[tuple[str, Requirement]] = []
        for table in group.tables:
            found = engine.requirements_in(table.table.rows) or ()
            texts = {r.id_text: r.body for r in found}
            by_id = {r.id_text: r for r in found}
            for row in table.rows:
                if row.req_id not in texts:
                    unread.append(row.req_id)
                    continue
                read += 1
                got.append((table.document, by_id[row.req_id]))
                documents.add(table.document)
                # A merged ID cell joins several rows' texts.
                if row.text not in texts[row.req_id]:
                    misread.append(row.req_id)
        results.append(_Result(read, len(documents), tuple(unread), tuple(misread), tuple(got)))
    return results


def _report(result: _Result) -> str:
    text = f"{_plural(result.read, 'requirement')} in {_plural(result.documents, 'document')}"
    if result.unread:
        text += f"; {_plural(len(result.unread), 'row')} that look like requirements weren't read: {_examples(result.unread)}"
    if result.misread:
        text += f"; {_plural(len(result.misread), 'row')} weren't read from the column that looks like their text: {_examples(result.misread)}"
    return text


# The draft -----------------------------------------------------------------


def _readings(documents: Sequence[DocxTables]) -> list[Reading]:
    """Each table that holds requirements or looks like it might, as a table
    of rows or as a card."""
    readings: list[Reading] = []
    for doc in documents:
        cards: list[Reading] = []
        for position, table in enumerate(doc.tables, start=1):
            rows = read_requirements(doc.path, position, table)
            if rows is not None and rows.text_name and rows.has_header:
                readings.append(rows)
                continue
            card = read_card(doc.path, position, table)
            if card is not None:
                cards.append(card)
            elif rows is not None:
                readings.append(rows)
        # A label whose ID repeats in one document names something else's.
        seen = Counter((header_key(c.id_name), c.rows[0].req_id) for c in cards)
        repeating = {label for (label, _), count in seen.items() if count > 1}
        readings += [c for c in cards if header_key(c.id_name) not in repeating]
    return readings


def _assess(readings: Sequence[Reading]) -> tuple[list[Reading], list[Reading], list[Reading], set[str]]:
    """The tables to draft ticked layouts for, unticked ones and the rest, and
    the prefixes that are familiar."""
    requirements = [r for r in readings if not r.other]
    defined = {row.req_id for r in requirements if r.strong for row in r.rows}
    familiar = set(COMMON_PREFIXES) | {f for r in requirements if r.strong for f in r.families}

    sure: list[Reading] = []
    unsure: list[Reading] = []
    other = [r for r in readings if r.other]
    for reading in requirements:
        if reading.strong:
            sure.append(reading)
        elif sum(row.req_id in defined for row in reading.rows) >= ID_MIN_SHARE * len(reading.rows):
            other.append(replace(reading, other="it repeats IDs defined in another table"))
        elif reading.doubt:
            unsure.append(reading)
        elif sum(f in familiar for f in reading.families) >= ID_MIN_SHARE * len(reading.rows):
            sure.append(reading)
        else:
            unsure.append(
                replace(reading, doubt=f"`{reading.families[0]}` IDs aren't seen under a requirement header")
            )
    return sure, unsure, other, familiar


def _groups(tables: Sequence[Reading]) -> list[_Group]:
    """Row tables' groups in the order to try them, then the cards'."""
    rows = [t for t in tables if t.kind == "table"]
    cards = [t for t in tables if t.kind == "card"]
    return _in_order(_group(rows)) + _group(cards)


def _numbered(group: _Group, number: int) -> dict[str, Any]:
    return {
        "id": f"ly-suggested-{number:02d}-{group.slug()}",
        "name": group.title().replace("`", '"'),
        "kind": group.kind,
        **group.layout(),
    }


@dataclass(frozen=True)
class _Lines:
    """The prefixes one heading or paragraph layout reads."""

    kind: str
    reads_on: bool
    prefixes: tuple[Prefix, ...]

    @property
    def entries(self) -> list[Entry]:
        return [entry for prefix in self.prefixes for entry in prefix.entries]

    @property
    def ids(self) -> list[str]:
        return [entry.req_id for entry in self.entries]

    @property
    def typed(self) -> bool:
        return not self.prefixes[0].name

    def pattern(self, width: int) -> _Pattern:
        if self.typed:
            return _Pattern(r"^\d+(?:\.\d+){2,}$", "{}")
        return _pattern(self.ids, width)

    def title(self) -> str:
        what = "Headings" if self.kind == "heading" else "Paragraphs and list items"
        names = ", ".join(f"`{p.name}`" for p in self.prefixes if p.name) or "a typed number"
        below = ", with what is below them" if self.reads_on else ""
        return f"{what} that start with {names}{below}"

    def layout(self, number: int) -> dict[str, Any]:
        slug = _slug(" ".join([self.kind, *(p.name for p in self.prefixes)]))
        layout: dict[str, Any] = {
            "id": f"ly-suggested-{number:02d}-{slug}",
            "name": self.title().replace("`", ""),
            "kind": self.kind,
        }
        if self.reads_on:
            layout["reads_on"] = True
        return layout


def _line_groups(prefixes: Sequence[Prefix]) -> list[_Lines]:
    """One layout per kind, way of reading on and shape of ID: headings first.
    Unfamiliar prefixes get layouts of their own, so that turning on the others
    doesn't bring them along (#184)."""
    grouped: dict[tuple[str, bool, bool, bool, bool], list[Prefix]] = defaultdict(list)
    for prefix in prefixes:
        ids = [e.req_id for e in prefix.entries]
        unfamiliar = UNFAMILIAR in prefix.doubt
        grouped[(prefix.kind, prefix.reads_on, not _all_simple(ids), not prefix.name, unfamiliar)].append(prefix)
    return [_Lines(key[0], key[1], tuple(grouped[key])) for key in sorted(grouped)]


def suggest_docx(documents: Sequence[DocxTables]) -> Proposal:
    template = config_template("docx")
    assert template is not None
    draft: dict[str, Any] = {**template, "name": DRAFT_NAME}
    flags = str(draft["id_flags"])
    suggestions: list[Suggestion] = []
    unmapped: list[Finding] = []
    documents = sorted(documents, key=lambda d: d.path)
    sure_tables, unsure_tables, other_tables, familiar = _assess(_readings(documents))

    # Draft the confident table and card layouts, try them, and doubt any that misreads.
    conflicting: list[Reading] = []
    while True:
        groups = _groups(sure_tables)
        few = [g for g in groups if len(g.rows) < MIN_ROWS]
        groups = [g for g in groups if g not in few]
        if not groups:
            break
        simple = [i for g in groups if _all_simple(g.ids) for i in g.ids]
        every = [i for g in groups for i in g.ids]
        trial_shared = _pattern(simple or every, _width(every))
        trial_layouts = []
        for number, group in enumerate(groups, start=1):
            layout = _numbered(group, number)
            if simple and not _all_simple(group.ids):
                layout |= _pattern(group.ids, _width(every)).settings(flags)
            trial_layouts.append(layout)
        trial = {**draft, **trial_shared.settings(flags), "layouts": trial_layouts}
        results = _try(trial, groups)
        taken = _taken(RuleEngine(rule_file_from_dict(trial)), conflicting)
        bad = [
            group
            for group, layout, result in zip(groups, trial_layouts, results)
            if len(result.misread) + taken[layout["id"]] > MAX_MISREAD_SHARE * len(group.rows)
        ]
        if not bad:
            break
        for group in bad:
            sure_tables = [t for t in sure_tables if t not in group.tables]
            doubted = [replace(t, doubt="other tables with these headers use another column") for t in group.tables]
            conflicting += doubted
            unsure_tables += doubted
    for group in few:
        unsure_tables += [replace(t, doubt=f"one row is {TOO_FEW}") for t in group.tables]

    # What the ticked tables and cards read, so that lines repeating it need no layout.
    covered: set[tuple[str, str]] = set()
    if groups:
        engine = RuleEngine(rule_file_from_dict(trial))
        for doc in documents:
            covered |= {(doc.path, r.id_text) for r in doc.read(engine)}
    entries = [entry for doc in documents for entry in read_lines(doc.path, doc.blocks)]
    prefixes = judge(entries, familiar, covered)
    sure_lines = _line_groups([p for p in prefixes if not p.other and not p.doubt])
    unsure_lines = _line_groups([p for p in prefixes if not p.other and p.doubt])

    # One number width, so that the same ID is written the same way by each layout.
    ticked: list[_Group | _Lines] = [*groups, *sure_lines]
    ticked_ids = [i for g in ticked for i in g.ids]
    width = _width(ticked_ids)
    of_tables = [i for g in groups for i in g.ids] or [i for g in sure_lines for i in g.ids]
    simple = [i for g in (groups or sure_lines) if _all_simple(g.ids) for i in g.ids]
    shared = _pattern(simple or of_tables, width) if ticked else None

    def own_settings(group: _Group | _Lines) -> dict[str, str]:
        """A layout's own pattern, unless the shared one is just right for it."""
        if isinstance(group, _Lines):
            pattern = group.pattern(width)
        elif group.kind == "table" and (_all_simple(group.ids) or not simple):
            return {}
        else:
            pattern = _pattern(group.ids, width)
        return {} if pattern == shared else pattern.settings(flags)

    def layout_of(group: _Group | _Lines, number: int) -> dict[str, Any]:
        layout = group.layout(number) if isinstance(group, _Lines) else _numbered(group, number)
        return layout | own_settings(group)

    layouts = [layout_of(group, number) for number, group in enumerate(ticked, start=1)]
    if shared is not None:
        trial = {**draft, **shared.settings(flags), "layouts": layouts}
        _id_suggestions(groups, sure_lines, shared, simple or of_tables, suggestions)
        results = _try(trial, groups) if groups else []
        results += _try_lines(trial, layouts[len(groups) :], sure_lines, documents)
        for drafted, layout, result in zip(ticked, layouts, results):
            evidence = f"{drafted.title()}: {_report(result)}"
            if isinstance(drafted, _Group):
                evidence += _passed_over(drafted)
            suggestions.append(_layout_suggestion(layout, evidence, result, applied=True))
        _title(groups, sure_lines, suggestions)
        for drafted in ticked:
            if not _all_simple(drafted.ids):
                unmapped.append(_kept_as_written(drafted.title(), drafted.ids))
    else:
        unmapped.append(
            Finding(
                subject="Requirement IDs",
                reason="not_found",
                evidence="nothing was sure enough to draft a layout from; the default ID pattern is kept",
            )
        )

    unsure: list[_Group | _Lines] = [*_groups(unsure_tables), *unsure_lines]
    for number, drafted in enumerate(unsure, start=len(layouts) + 1):
        # As wide as the ticked layouts write numbers, so that turning this one
        # on doesn't write an ID a second way. Its own where they write none.
        own_width = width if any(map(_is_simple, ticked_ids)) else _width(drafted.ids)
        if isinstance(drafted, _Lines):
            layout = drafted.layout(number) | drafted.pattern(own_width).settings(flags)
            [result] = _try_lines({**draft, "layouts": [layout]}, [layout], [drafted], documents)
            doubts = "; ".join(dict.fromkeys(p.doubt for p in drafted.prefixes))
            passed = ""
        else:
            layout = _numbered(drafted, number) | _pattern(drafted.ids, own_width).settings(flags)
            [result] = _try({**draft, "layouts": [layout]}, [drafted])
            doubts = "; ".join(dict.fromkeys(t.doubt for t in drafted.tables))
            passed = _passed_over(drafted)
        evidence = f"{drafted.title()}: would read {_report(result)}. Unsure: {doubts}{passed}"
        unlikely = _unlikely(drafted, result)
        suggestions.append(_layout_suggestion(layout, evidence, result, applied=False, doubt=doubts, likely=not unlikely))

    unmapped += _other_findings(other_tables)
    unmapped += _other_lines([p for p in prefixes if p.other])
    _categories([t for g in groups for t in g.tables], suggestions)

    for suggestion in suggestions:
        if suggestion.applied:
            apply_suggestion(draft, suggestion)
    return Proposal(draft=canonical(draft), suggestions=tuple(suggestions), unmapped=tuple(unmapped))


def _try_lines(
    draft: dict[str, Any],
    layouts: Sequence[dict[str, Any]],
    groups: Sequence[_Lines],
    documents: Sequence[DocxTables],
) -> list[_Result]:
    """Run the drafted rules on whole documents, for the heading and paragraph layouts."""
    if not groups:
        return []
    engine = RuleEngine(rule_file_from_dict(draft))
    by_layout: Counter[str] = Counter()
    documents_of: dict[str, set[str]] = defaultdict(set)
    read: set[tuple[str, str]] = set()
    got: dict[str, list[tuple[str, Requirement]]] = defaultdict(list)
    for doc in documents:
        for requirement in doc.read(engine):
            by_layout[requirement.rule_id] += 1
            documents_of[requirement.rule_id].add(doc.path)
            read.add((doc.path, requirement.id_text))
            got[requirement.rule_id].append((doc.path, requirement))
    return [
        _Result(
            by_layout[layout["id"]],
            len(documents_of[layout["id"]]),
            tuple(e.req_id for e in group.entries if (e.document, e.req_id) not in read),
            found=tuple(got[layout["id"]]),
        )
        for layout, group in zip(layouts, groups)
    ]


def _id_suggestions(
    groups: Sequence[_Group],
    lines: Sequence[_Lines],
    shared: _Pattern,
    ids: Sequence[str],
    suggestions: list[Suggestion],
) -> None:
    if groups:
        tables = [t for g in groups for t in g.tables]
        documents = {t.document for t in tables}
        if any(g.kind == "card" for g in groups):
            where, unit = "table or card like", "row"
        else:
            where = f"table {'first column' if all(t.id_index == 0 for t in tables) else 'ID column'} like"
            unit = "row"
    else:
        documents = {e.document for g in lines for e in g.entries}
        where, unit = "heading or paragraph like", "line"
    evidence = f"{where} `{ids[0]}`: {_plural(len(ids), unit)} in {_plural(len(documents), 'document')}"
    prefixes = sorted({m.group(1).upper() for i in ids if (m := _PREFIX.fullmatch(i))})
    suggestions.append(
        Suggestion(
            id="id_pattern",
            label=f"Requirement IDs: {', '.join(f'{p}…' for p in prefixes)}",
            evidence=evidence,
            applied=True,
            path=("id_pattern",),
            value=shared.pattern,
        )
    )
    width = re.search(r":0(\d+)d", shared.id_format)
    example = f"{prefixes[0]}{'1'.zfill(int(width.group(1)))}" if width else "as written"
    suggestions.append(
        Suggestion(
            id="id_format",
            label=f"ID format: {example}",
            evidence=evidence,
            applied=True,
            path=("id_format",),
            value=shared.id_format,
        )
    )


def _samples(found: Sequence[tuple[str, Requirement]]) -> tuple[tuple[Sample, ...], tuple[str, ...]]:
    """(a few of the requirements, their prefixes): one of each prefix before a
    second of any, and of one prefix, one of each document first."""
    by_prefix: dict[str, dict[str, list[tuple[str, Requirement]]]] = defaultdict(lambda: defaultdict(list))
    for document, requirement in found:
        by_prefix[family(requirement.id_text)][document].append((document, requirement))
    sizes = {prefix: sum(map(len, documents.values())) for prefix, documents in by_prefix.items()}
    prefixes = sorted(by_prefix, key=lambda p: (-sizes[p], p))
    taken = in_turn([in_turn(list(by_prefix[p].values()), _SAMPLES) for p in prefixes], _SAMPLES)
    samples = tuple(
        Sample(requirement.req_id, clip(requirement.body), word_count(requirement.body), document)
        for document, requirement in taken
    )
    return samples, tuple(p for p in prefixes if p)


def _unlikely(drafted: _Group | _Lines, result: _Result) -> bool:
    """Whether most of what the layout reads is more likely something else."""
    if isinstance(drafted, _Lines):
        doubtful = {p.name for p in drafted.prefixes if any(sign in p.doubt for sign in _UNLIKELY)}
    else:
        doubtful = {f for t in drafted.tables if any(sign in t.doubt for sign in _UNLIKELY) for f in t.families}
    families = [family(requirement.id_text) for _, requirement in result.found]
    return 2 * sum(f in _ELSEWHERE or f in doubtful for f in families) > len(families)


def _layout_suggestion(
    layout: dict[str, Any], evidence: str, result: _Result, applied: bool, doubt: str = "", likely: bool = True
) -> Suggestion:
    samples, prefixes = _samples(result.found)
    return Suggestion(
        id=f"layout:{layout['id']}",
        label=layout["name"],
        evidence=evidence,
        applied=applied,
        path=("layouts",),
        value=layout,
        sample_count=result.read,
        samples=samples,
        prefixes=prefixes,
        doubt=doubt,
        likely=likely,
    )


def _passed_over(group: _Group) -> str:
    names = sorted({name for t in group.tables for name in t.passed_over} - set(group.text_names))
    return f" (text is not {' or '.join(f'`{n}`' for n in names)})" if names else ""


def _kept_as_written(subject: str, ids: Sequence[str]) -> Finding:
    ids = [i for i in ids if not _is_simple(i)]
    spellings: dict[str, set[str]] = defaultdict(set)
    for req_id in ids:
        spellings[re.sub(r"[-_.\s‐‑]", "", req_id).upper()].add(req_id)
    twice = sorted(i for s in spellings.values() if len(s) > 1 for i in s)
    evidence = (
        f"IDs like {_examples(ids)} are kept as written; other sources must write them the same way to join them"
    )
    if twice:
        evidence += f". Some are spelled more than one way, and stay apart: {_examples(twice)}"
    return Finding(subject=subject, reason="kept_as_written", evidence=evidence)


def _other_findings(tables: Sequence[Reading]) -> list[Finding]:
    """One finding per kind of table left out, with a sample row."""
    kinds: dict[tuple[str, str], list[Reading]] = defaultdict(list)
    for table in tables:
        subject = f"Table `{' | '.join(table.headers)}`" if table.headers else "Table without a header"
        kinds[(subject, table.other)].append(table)
    findings = []
    for (subject, why), found in sorted(kinds.items()):
        first = found[0]
        sample = " | ".join(cell for cell in first.table.rows[1 if first.has_header else 0].cells if cell)[:120]
        findings.append(
            Finding(
                subject=subject,
                reason="not_included",
                evidence=f"{subject} in {_plural(len(found), 'place')}, not read: {why}; e.g. `{sample}`",
            )
        )
    return findings


def _other_lines(prefixes: Sequence[Prefix]) -> list[Finding]:
    """One finding per prefix of lines left out, with a sample."""
    findings = []
    for prefix in prefixes:
        if not prefix.name:
            continue
        what = "headings" if prefix.kind == "heading" else "paragraphs"
        subject = f"`{prefix.name}` {what}"
        first = prefix.entries[0]
        sample = f"{first.req_id} {first.own}".strip()[:120]
        findings.append(
            Finding(
                subject=subject,
                reason="not_included",
                evidence=f"{_plural(len(prefix.entries), 'line')} of {subject} not read: {prefix.other}; e.g. `{sample}`",
            )
        )
    return findings


def _text_columns(groups: Sequence[_Group]) -> str:
    names = list(dict.fromkeys(name for group in groups for name in group.text_names))
    return "column " + " or ".join(f"`{n}`" for n in names) if names else "the text column"


def _title(groups: Sequence[_Group], lines: Sequence[_Lines], suggestions: list[Suggestion]) -> None:
    texts = [row.text for group in groups for row in group.rows]
    texts += [entry.text for group in lines for entry in group.entries]
    filled = sum(map(bool, texts))
    if texts and filled >= ID_MIN_SHARE * len(texts):
        where = f"{_text_columns(groups)} after the ID" if groups else "after the ID"
        unit = "line" if not groups else "row"
        suggestions.append(
            Suggestion(
                id="title_from",
                label="Title: first line of the text",
                evidence=f"{where}: text in {filled} of {_plural(len(texts), unit)} → title from its first line",
                applied=True,
                path=("title_from",),
                value="first_line",
            )
        )


def _categories(tables: Sequence[Reading], suggestions: list[Suggestion]) -> None:
    """A signal matches its word in the requirement's text, not the column,
    so it is the user's call."""
    found: dict[tuple[str, str], int] = Counter(pair for table in tables for pair in table.categories)
    seen: set[str] = set()
    for (name, value), count in sorted(found.items()):
        slug = _slug(value) or "value"
        if slug in seen:
            continue
        seen.add(slug)
        suggestions.append(
            Suggestion(
                id=f"category:{slug}",
                label=f"Category signal: {value}",
                evidence=f"column `{name}`: `{value}` in {_plural(count, 'row')}; the signal matches the word in the requirement's text",
                applied=False,
                path=("category_signals",),
                value={
                    "id": f"cs-suggested-{slug}",
                    "name": value,
                    "pattern": rf"\b{re.escape(value)}\b",
                    "flags": "IGNORECASE",
                },
            )
        )
