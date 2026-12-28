"""Suggest a Word rule file from a folder's tables (#153, ADR-0046).

Pure: it is given each document's tables as rows of cell text (merged cells
already collapsed, as the adapter reads them) and reads nothing itself.

The rule engine reads a requirement's ID from a table's first column and its
text from the second (`rules/engine.py`). So:

- a first column of ID-like values (`BR01`, `REQ-12`) becomes `id_pattern`
  and `id_format`, for its most common prefix only: one config reads one
  prefix, and any other is reported;
- a text second column is what `title_from: first_line` reads;
- a `Category` or `Type` column's values become unticked category-signal
  suggestions: a signal matches its word in the requirement's text, not the
  column, so it is the user's call.

Designed on the bundled sample and common patterns; to be tuned on a real
spec later.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from app.configs.templates import config_template
from app.pipeline.suggest.obsidian import DRAFT_NAME
from app.pipeline.suggest.types import Finding, Proposal, Suggestion, apply_suggestion, canonical

_ID_RE = re.compile(r"^([A-Za-z]{1,10})[-_\s]*(\d{1,6})$")
_CATEGORY_HEADER_RE = re.compile(r"^(category|categories|type|kind)$", re.IGNORECASE)
# A column is ID-like when this share of its rows, header aside, are IDs.
ID_MIN_SHARE = 0.8
ID_MIN_ROWS = 2


@dataclass(frozen=True)
class DocxTables:
    """A Word document: its path relative to the folder, with `/`, and its
    tables, each a list of rows of cell text. `skipped` is how many empty
    leading columns each table was read without, when any were."""

    path: str
    tables: tuple[tuple[tuple[str, ...], ...], ...]
    skipped: tuple[int, ...] = ()


@dataclass
class _Prefix:
    rows: int = 0
    example: str = ""
    digits: int = 0
    documents: set[str] = field(default_factory=set)


def _plural(count: int, word: str) -> str:
    return f"{count} {word}" if count == 1 else f"{count} {word}s"


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "value"


def _id_column(table: Sequence[Sequence[str]], column: int) -> list[re.Match[str]] | None:
    """The ID matches in `column`, if it is ID-like; the first row may be a header.
    Blank rows, as a template leaves them, don't count."""
    cells = [row[column] for row in table if len(row) > column and any(row)]
    body = cells[1:] if cells and not _ID_RE.match(cells[0]) else cells
    matches = [m for m in (_ID_RE.match(c) for c in body) if m]
    if len(matches) < ID_MIN_ROWS or len(matches) < ID_MIN_SHARE * len(body):
        return None
    return matches


def suggest_docx(documents: Sequence[DocxTables]) -> Proposal:
    template = config_template("docx")
    assert template is not None
    draft: dict[str, Any] = {**template, "name": DRAFT_NAME}
    suggestions: list[Suggestion] = []
    unmapped: list[Finding] = []

    prefixes: dict[str, _Prefix] = defaultdict(_Prefix)
    elsewhere: dict[str, int] = Counter()  # ID-like columns that aren't the first, by header
    for doc in sorted(documents, key=lambda d: d.path):
        for index, table in enumerate(doc.tables):
            skipped = doc.skipped[index] if doc.skipped else 0
            width = max((len(row) for row in table), default=0)
            first = _id_column(table, 0)
            for match in first or ():
                found = prefixes[match.group(1).upper()]
                found.rows += 1
                found.example = found.example or match.group(0)
                found.digits = max(found.digits, len(match.group(2)))
                found.documents.add(doc.path)
            if first:
                continue
            for column in range(1, width):
                if _id_column(table, column):
                    header = table[0][column] if len(table[0]) > column else ""
                    elsewhere[header or f"column {skipped + column + 1}"] += 1
                    break

    chosen = min(prefixes, key=lambda p: (-prefixes[p].rows, p), default=None)
    if chosen is None:
        unmapped.append(
            Finding(
                subject="Requirement IDs",
                reason="not_found",
                evidence="no table's first column looks like `BR01` or `REQ-12`; the default ID pattern is kept",
            )
        )
    else:
        found = prefixes[chosen]
        width = max(2, found.digits)
        docs = _plural(len(found.documents), "document")
        evidence = f"table first column like `{found.example}`: {_plural(found.rows, 'row')} in {docs}"
        suggestions += [
            Suggestion(
                id="id_pattern",
                label=f"Requirement IDs: {chosen}…",
                evidence=evidence,
                applied=True,
                path=("id_pattern",),
                value=rf"^{re.escape(chosen)}[-\s]*(\d+)$",
            ),
            Suggestion(
                id="id_format",
                label=f"ID format: {chosen}{'1'.zfill(width)}",
                evidence=evidence,
                applied=True,
                path=("id_format",),
                value=f"{chosen}{{:0{width}d}}",
            ),
        ]
        for other in sorted(p for p in prefixes if p != chosen):
            unmapped.append(
                Finding(
                    subject=f"{other} IDs",
                    reason="not_included",
                    evidence=(
                        f"table first column like `{prefixes[other].example}`: {_plural(prefixes[other].rows, 'row')}, "
                        f"not read: a config reads one prefix, and `{chosen}` has more rows"
                    ),
                )
            )

    for header in sorted(elsewhere):
        unmapped.append(
            Finding(
                subject=header,
                reason="unsupported",
                evidence=f"column `{header}` looks like IDs in {_plural(elsewhere[header], 'table')}, but the rules read IDs from a table's first column",
            )
        )

    if chosen is not None:
        _title_and_categories(documents, chosen, suggestions)

    for suggestion in suggestions:
        if suggestion.applied:
            apply_suggestion(draft, suggestion)
    return Proposal(draft=canonical(draft), suggestions=tuple(suggestions), unmapped=tuple(unmapped))


def _title_and_categories(documents: Sequence[DocxTables], prefix: str, suggestions: list[Suggestion]) -> None:
    """From the chosen prefix's rows: the text column after the ID, and any
    Category/Type column's values."""
    text_rows = 0
    id_rows = 0
    text_header = ""
    categories: dict[str, Counter[str]] = defaultdict(Counter)
    for doc in sorted(documents, key=lambda d: d.path):
        for table in doc.tables:
            if not table:
                continue
            header = table[0] if not _ID_RE.match(table[0][0] if table[0] else "") else ()
            category_columns = [i for i, cell in enumerate(header) if i > 1 and _CATEGORY_HEADER_RE.match(cell.strip())]
            for row in table:
                match = _ID_RE.match(row[0]) if row else None
                if not match or match.group(1).upper() != prefix:
                    continue
                id_rows += 1
                if len(row) > 1 and re.search(r"[A-Za-z]{2}", row[1]) and not _ID_RE.match(row[1]):
                    text_rows += 1
                    text_header = text_header or (header[1] if len(header) > 1 else "")
                for column in category_columns:
                    if len(row) > column and 0 < len(row[column].strip()) <= 40:
                        categories[header[column].strip()][row[column].strip()] += 1

    if id_rows and text_rows >= ID_MIN_SHARE * id_rows:
        text_column = f"column `{text_header}`" if text_header else "the second column"
        suggestions.append(
            Suggestion(
                id="title_from",
                label="Title: first line of the text",
                evidence=f"{text_column} after the ID: text in {text_rows} of {_plural(id_rows, 'row')} → title from its first line",
                applied=True,
                path=("title_from",),
                value="first_line",
            )
        )

    for name in sorted(categories):
        for value in sorted(categories[name]):
            count = categories[name][value]
            suggestions.append(
                Suggestion(
                    id=f"category:{_slug(value)}",
                    label=f"Category signal: {value}",
                    evidence=f"column `{name}`: `{value}` in {_plural(count, 'row')}; the signal matches the word in the requirement's text",
                    applied=False,
                    path=("category_signals",),
                    value={
                        "id": f"cs-suggested-{_slug(value)}",
                        "name": value,
                        "pattern": rf"\b{re.escape(value)}\b",
                        "flags": "IGNORECASE",
                    },
                )
            )
