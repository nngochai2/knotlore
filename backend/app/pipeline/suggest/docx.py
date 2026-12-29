"""Suggest a Word rule file from a folder's tables (#153, #183, ADR-0046).

Pure: it is given each document's tables as the adapter reads them and reads
nothing itself. `tables.py` reads one table; this module groups the tables
into `table` layouts (ADR-0049), writes the ID pattern, and runs the drafted
rules over the sample to say what they read.

A layout is ticked only when its text column is named as one of requirements,
or its ID prefix is a familiar one. Every other guess is offered unticked, and
a table that is clearly something else is only listed.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Any

from app.configs.templates import config_template
from app.pipeline.rules.engine import RuleEngine, TableRow, column_named, header_row
from app.pipeline.rules.schema import TableLayout, rule_file_from_dict
from app.pipeline.suggest.obsidian import DRAFT_NAME
from app.pipeline.suggest.tables import (
    COMMON_PREFIXES,
    ID_MIN_SHARE,
    DocxTable,
    Reading,
    Row,
    header_key,
    read_requirements,
)
from app.pipeline.suggest.types import Finding, Proposal, Suggestion, apply_suggestion, canonical

__all__ = ["DocxTable", "DocxTables", "suggest_docx"]

# A layout needs this many ID rows in the sample to be ticked.
MIN_ROWS = 2
# And may read this share of its rows from the wrong column at most.
MAX_MISREAD_SHARE = 0.1
_EXAMPLES = 3

_SIMPLE_ID = re.compile(r"([A-Za-z]{1,10})([-_.\s‐‑]*)(\d{1,6})")
_PREFIX = re.compile(r"(.*?[A-Za-z][A-Za-z0-9]*?)([-_.\s‐‑]*)\d{1,6}(?:[._‐‑-]\d{1,6})*[a-z]?")


@dataclass(frozen=True)
class DocxTables:
    """A Word document: its path relative to the folder, with `/`, and its
    tables."""

    path: str
    tables: tuple[DocxTable, ...]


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


def _all_simple(ids: Sequence[str]) -> bool:
    """Letters, a separator and a number, which a format can rewrite."""
    return all(_SIMPLE_ID.fullmatch(req_id) for req_id in ids)


def _pattern(ids: Sequence[str]) -> _Pattern:
    """A pattern matching every one of `ids`. Simple ones are written one way,
    as `id_format` has always done; others stay as written, so that no two
    become one."""
    simple = _all_simple(ids)
    matches = [m for i in ids if (m := (_SIMPLE_ID if simple else _PREFIX).fullmatch(i))]
    seen = "".join(ids if not simple else (m.group(2) for m in matches))
    extra = "".join(c for c in "_.‐‑" if c in seen)
    separator = rf"[-{extra}\s]*"
    prefixes = sorted({m.group(1).upper() for m in matches}, key=lambda p: (-len(p), p) if not simple else (0, p))
    if not simple:
        names = "|".join(re.escape(p) for p in prefixes)
        return _Pattern(rf"^(?:{names}){separator}\d+(?:[._‐‑-]\d+)*[a-z]?$", "{}")
    width = max(2, max(len(m.group(3)) for m in matches))
    if len(prefixes) == 1:
        return _Pattern(rf"^{prefixes[0]}{separator}(\d+)$", f"{prefixes[0]}{{:0{width}d}}")
    names = "|".join(prefixes)
    return _Pattern(
        rf"^(?P<prefix>{names}){separator}(?P<number>\d+)$", f"{{prefix}}{{number:0{width}d}}"
    )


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

    def layout(self) -> dict[str, Any]:
        columns: dict[str, Any] = {}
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
        ids = " or ".join(f"`{n}`" for n in self.id_names) or f"column {self.id_column}"
        texts = " or ".join(f"`{n}`" for n in self.text_names) or f"column {self.text_column}"
        return f"IDs in {ids}, text in {texts}"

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
        for table in group.tables:
            found = engine.requirements_in(table.table.rows) or ()
            texts = {r.id_text: r.body for r in found}
            for row in table.rows:
                if row.req_id not in texts:
                    unread.append(row.req_id)
                    continue
                read += 1
                documents.add(table.document)
                # A merged ID cell joins several rows' texts.
                if row.text not in texts[row.req_id]:
                    misread.append(row.req_id)
        results.append(_Result(read, len(documents), tuple(unread), tuple(misread)))
    return results


def _report(result: _Result) -> str:
    text = f"{_plural(result.read, 'requirement')} in {_plural(result.documents, 'document')}"
    if result.unread:
        text += f"; {_plural(len(result.unread), 'row')} that look like requirements weren't read: {_examples(result.unread)}"
    if result.misread:
        text += f"; {_plural(len(result.misread), 'row')} weren't read from the column that looks like their text: {_examples(result.misread)}"
    return text


# The draft -----------------------------------------------------------------


def _assess(documents: Sequence[DocxTables]) -> tuple[list[Reading], list[Reading], list[Reading]]:
    """The tables to draft ticked layouts for, unticked ones, and the rest."""
    readings = [
        reading
        for doc in sorted(documents, key=lambda d: d.path)
        for position, table in enumerate(doc.tables, start=1)
        if (reading := read_requirements(doc.path, position, table)) is not None
    ]
    requirements = [r for r in readings if not r.other]
    defined = {row.req_id for r in requirements if r.strong for row in r.rows}
    familiar = COMMON_PREFIXES | {f for r in requirements if r.strong for f in r.families}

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
    return sure, unsure, other


def _numbered(group: _Group, number: int, name: str) -> dict[str, Any]:
    return {"id": f"ly-suggested-{number:02d}-{group.slug()}", "name": name, "kind": "table", **group.layout()}


def suggest_docx(documents: Sequence[DocxTables]) -> Proposal:
    template = config_template("docx")
    assert template is not None
    draft: dict[str, Any] = {**template, "name": DRAFT_NAME}
    flags = str(draft["id_flags"])
    suggestions: list[Suggestion] = []
    unmapped: list[Finding] = []
    sure_tables, unsure_tables, other_tables = _assess(documents)

    # Draft the confident layouts, try them, and doubt any that misreads.
    conflicting: list[Reading] = []
    while True:
        groups = _in_order(_group(sure_tables))
        few = [g for g in groups if len(g.rows) < MIN_ROWS]
        groups = [g for g in groups if g not in few]
        simple = [i for g in groups if _all_simple(g.ids) for i in g.ids]
        shared = _pattern(simple or [i for g in groups for i in g.ids]) if groups else None
        layouts = []
        for number, group in enumerate(groups, start=1):
            layout = _numbered(group, number, group.title().replace("`", ""))
            if simple and not _all_simple(group.ids):
                layout |= _pattern(group.ids).settings(flags)
            layouts.append(layout)
        if shared is None:
            results: list[_Result] = []
            break
        trial = {**draft, **shared.settings(flags), "layouts": layouts}
        results = _try(trial, groups)
        taken = _taken(RuleEngine(rule_file_from_dict(trial)), conflicting)
        bad = [
            group
            for group, layout, result in zip(groups, layouts, results)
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
        unsure_tables += [replace(t, doubt="one row is too few to go by") for t in group.tables]

    if shared is not None:
        ids = [i for g in groups for i in g.ids] if not simple else simple
        _id_suggestions(groups, shared, ids, suggestions)
        for number, (group, layout, result) in enumerate(zip(groups, layouts, results), start=1):
            evidence = f"{group.title()}: {_report(result)}{_passed_over(group)}"
            suggestions.append(_layout_suggestion(layout, group, evidence, applied=True))
        _title(groups, suggestions)
        for group in groups:
            if not _all_simple(group.ids):
                unmapped.append(_kept_as_written(group))
    else:
        unmapped.append(
            Finding(
                subject="Requirement IDs",
                reason="not_found",
                evidence="no table was sure enough to draft a layout from; the default ID pattern is kept",
            )
        )

    for number, group in enumerate(_in_order(_group(unsure_tables)), start=len(layouts) + 1):
        layout = _numbered(group, number, group.title().replace("`", ""))
        layout |= _pattern(group.ids).settings(flags)
        [result] = _try({**draft, "layouts": [layout]}, [group])
        doubts = "; ".join(dict.fromkeys(t.doubt for t in group.tables))
        evidence = f"{group.title()}: would read {_report(result)}. Unsure: {doubts}{_passed_over(group)}"
        suggestions.append(_layout_suggestion(layout, group, evidence, applied=False))

    unmapped += _other_findings(other_tables)
    _categories([t for g in groups for t in g.tables], suggestions)

    for suggestion in suggestions:
        if suggestion.applied:
            apply_suggestion(draft, suggestion)
    return Proposal(draft=canonical(draft), suggestions=tuple(suggestions), unmapped=tuple(unmapped))


def _id_suggestions(
    groups: Sequence[_Group], shared: _Pattern, ids: Sequence[str], suggestions: list[Suggestion]
) -> None:
    tables = [t for g in groups for t in g.tables]
    documents = {t.document for t in tables}
    where = "first column" if all(t.id_index == 0 for t in tables) else "ID column"
    evidence = (
        f"table {where} like `{ids[0]}`: {_plural(len(ids), 'row')} in {_plural(len(documents), 'document')}"
    )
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


def _layout_suggestion(layout: dict[str, Any], group: _Group, evidence: str, applied: bool) -> Suggestion:
    return Suggestion(
        id=f"layout:{layout['id']}",
        label=f"Table layout: {layout['name']}",
        evidence=evidence,
        applied=applied,
        path=("layouts",),
        value=layout,
    )


def _passed_over(group: _Group) -> str:
    names = sorted({name for t in group.tables for name in t.passed_over} - set(group.text_names))
    return f" (text is not {' or '.join(f'`{n}`' for n in names)})" if names else ""


def _kept_as_written(group: _Group) -> Finding:
    spellings: dict[str, set[str]] = defaultdict(set)
    for req_id in group.ids:
        spellings[re.sub(r"[-_.\s‐‑]", "", req_id).upper()].add(req_id)
    twice = sorted(i for s in spellings.values() if len(s) > 1 for i in s)
    evidence = (
        f"IDs like {_examples(group.ids)} are kept as written; other sources must write them the same way to join them"
    )
    if twice:
        evidence += f". Some are spelled more than one way, and stay apart: {_examples(twice)}"
    return Finding(subject=group.title(), reason="kept_as_written", evidence=evidence)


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


def _text_columns(groups: Sequence[_Group]) -> str:
    names = list(dict.fromkeys(name for group in groups for name in group.text_names))
    return "column " + " or ".join(f"`{n}`" for n in names) if names else "the text column"


def _title(groups: Sequence[_Group], suggestions: list[Suggestion]) -> None:
    rows = [row for group in groups for row in group.rows]
    texts = sum(bool(row.text) for row in rows)
    if rows and texts >= ID_MIN_SHARE * len(rows):
        suggestions.append(
            Suggestion(
                id="title_from",
                label="Title: first line of the text",
                evidence=f"{_text_columns(groups)} after the ID: text in {texts} of {_plural(len(rows), 'row')} → title from its first line",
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
