"""One Word table as a requirement card (#183): label and value rows, one
requirement to a table. Pure: rows in, a `Reading` out."""

from __future__ import annotations

import re
from collections.abc import Sequence

from app.pipeline.suggest.tables import (
    MIN_WORDS,
    STRONG_MIN_WORDS,
    Column,
    DocxTable,
    Reading,
    Row,
    family,
    header_key,
    looks_like_id,
    other_kind,
    text_column,
)

# A row above the ID that only names the two columns.
_CARD_HEADINGS = frozenset(["attribute", "description", "detail", "details", "field", "item", "property", "value"])
# Business rules are requirements, but a card's requirement row comes first.
_BUSINESS_RULE = re.compile(r"\bbusiness rules?\b")


def read_card(document: str, position: int, table: DocxTable) -> Reading | None:
    """The table as a requirement card, or None if it isn't one.

    Its ID is the first in the card and in its first two rows: a later row
    such as "Dependencies" or "Requirement(s)" holds other requirements' IDs."""
    rows = [tuple(cell for cell in row.cells) for row in table.rows]
    if len(rows) < 2 or any(row and looks_like_id(row[0]) for row in rows):
        return None
    heading_row = len(rows[0]) > 1 and all(header_key(cell) in _CARD_HEADINGS for cell in rows[0])
    first = next(
        ((at, i) for at, row in enumerate(rows) for i, cell in enumerate(row) if looks_like_id(cell)),
        None,
    )
    if first is None:
        return None
    at, index = first
    label = " ".join(rows[at][index - 1].split())
    if at > (2 if heading_row else 1) or not re.search(r"[^\W\d_]", label):
        return None

    values: dict[str, list[str]] = {}
    names: dict[str, str] = {}
    for row_at, row in enumerate(rows):
        if heading_row and row_at == 0:
            continue
        for name, value in zip(row, row[1:]):
            key = header_key(name)
            if not key or looks_like_id(name) or key == header_key(label):
                continue
            names.setdefault(key, " ".join(name.split()))
            if value.strip():
                values.setdefault(key, []).append(value.strip())
    columns = [Column(i, names[key], tuple(values.get(key, ()))) for i, key in enumerate(names)]
    text, doubt = _card_text(columns)
    if text is None:
        return None

    strong = text.named == "strong" and not doubt
    return Reading(
        document=document,
        position=position,
        table=table,
        rows=(Row(rows[at][index], text.values[0]),),
        id_name=label,
        text_name=text.name,
        has_header=True,
        id_index=0,
        text_index=0,
        headers=tuple(names.values()),
        strong=strong,
        passed_over=tuple(c.name for c in columns if c.named in ("strong", "weak") and c is not text),
        other=other_kind([c.name for c in columns], label, strong, [family(rows[at][index])], table.heading, card=True),
        doubt=doubt,
        kind="card",
    )


def _card_text(columns: Sequence[Column]) -> tuple[Column | None, str]:
    """As a table's text column is chosen, except that a requirement row beats
    a business rule row however long that one is."""
    requirements = [
        c
        for c in columns
        if c.named == "strong" and not _BUSINESS_RULE.search(header_key(c.name)) and c.is_text(STRONG_MIN_WORDS)
    ]
    if requirements:
        columns = [c for c in columns if not _BUSINESS_RULE.search(header_key(c.name))]
    text, doubt = text_column(columns)
    if requirements and text is not None and text.named == "weak":
        # A description twice as long as the requirement row holds the text.
        return text, doubt
    if doubt or (text is not None and not text.is_text(STRONG_MIN_WORDS if text.named == "strong" else MIN_WORDS)):
        return None, ""
    return text, doubt
