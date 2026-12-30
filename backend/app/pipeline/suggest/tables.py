"""One Word table as the suggester reads it (#183, ADR-0046 amendment).

Which column holds the IDs, which holds the text, and whether the table
looks like one of requirements at all. Pure: rows in, a `Reading` out.
"""

from __future__ import annotations

import re
import statistics
from collections.abc import Sequence
from dataclasses import dataclass

from app.pipeline.rules.engine import TableRow
from app.pipeline.rules.unread import ID_SHAPED

# A column holds IDs when this share of its filled cells look like one.
ID_MIN_SHARE = 0.8
# Words a column's typical cell needs to be text: under a header that says
# it holds requirements, and otherwise.
STRONG_MIN_WORDS = 2
MIN_WORDS = 4
MIN_DISTINCT_SHARE = 0.5
# A column this many times longer than another is the text, not the other.
LONGER = 2
# Prefixes requirements are commonly written with.
COMMON_PREFIXES = frozenset(
    ["BR", "BRL", "BRQ", "FR", "FREQ", "FRQ", "FUNC", "NF", "NFR", "NFREQ", "REQ", "RQ", "SR", "SRS", "SYR", "SYS", "SYSRS", "UR"]
)
OTHER_PREFIXES = frozenset(
    ["AI", "BUG", "CHG", "CR", "DEF", "ERR", "ISS", "ISSUE", "PN", "RISK", "RSK", "TC", "TEST", "TST"]
)

_NEVER = re.compile(
    r"\b(priority|status|owner|category|type|title|name|module|source|notes?|comments?|rationale|acceptance|"
    r"test|cases?|date|version|author|refs?|references?|id|key|no|number|phase|release|risk|results?)\b"
)
# "Statement" counts alone: an "Objective Statement" is something else.
_STRONG = re.compile(r"requirement|^statement$|\bbusiness rules?\b|\brule statement\b|anforderung|exigence|requisito|requerimiento|yêu cầu|要件|要求|需求")
_WEAK = re.compile(
    r"description|\bdetails?\b|specification|\btext\b|story|beschreibung|descripción|descrição|mô tả|内容|説明|描述"
)
# Headers only a table of another kind has, whatever its text column says.
_OTHER_HEADERS = re.compile(
    r"test (result|steps?)|expected (result|outcome)|actual (result|outcome)|pass ?/ ?fail|"
    r"likelihood|mitigation|price|part (number|no)|unit cost"
)
# Columns a traceability table has beside its IDs.
_TRACE_HEADERS = re.compile(
    r"test ?cases?|use ?cases?|diagram|srs ref|source files?|traceab|design ref|implemented (in|by)"
)
OTHER_HEADINGS = re.compile(r"traceab|change (history|log)|revision|version history|document history|glossary")
# These words also head chapters of requirements, so they only count against
# a table whose text column doesn't say it holds requirements.
DOUBTFUL_HEADINGS = re.compile(r"\brisks?\b|test (case|plan|result)|action items?|open issues?")

_FILE_NAME = re.compile(r"\S+\.[A-Za-z]{1,5}|\S*[/\\]\S+")
_CJK = re.compile(r"[぀-ヿ㐀-鿿가-힯]")


def looks_like_id(cell: str) -> bool:
    """Stricter than the warnings' test: the cell is the ID and nothing else,
    so a drafted pattern can match it as it stands."""
    return ID_SHAPED.fullmatch(cell) is not None


def family(req_id: str) -> str:
    """The first letters of an ID: `SRS` of `SRS-AGT-0004`."""
    found = re.match(r"[A-Za-z]+", req_id)
    return found.group(0).upper() if found else ""


def header_key(name: str) -> str:
    return " ".join(name.split()).casefold()


@dataclass(frozen=True)
class DocxTable:
    """A table's rows as the adapter reads them, and the heading above it."""

    rows: tuple[TableRow, ...]
    heading: str = ""


@dataclass(frozen=True)
class Row:
    req_id: str
    text: str


@dataclass(frozen=True)
class Reading:
    document: str
    position: int
    table: DocxTable
    # The ID column's cells and the text beside each.
    rows: tuple[Row, ...]
    # Header texts; empty where the table or the column has none.
    id_name: str
    text_name: str
    has_header: bool
    # Which cell of a data row, from 0.
    id_index: int
    text_index: int
    # Every header text of the table.
    headers: tuple[str, ...]
    # The text column's header says it holds requirements.
    strong: bool
    # Columns named like text that weren't chosen.
    passed_over: tuple[str, ...]
    # Why it is another kind of table, when it is.
    other: str = ""
    # Why the text column is doubtful, when it is.
    doubt: str = ""
    categories: tuple[tuple[str, str], ...] = ()
    # `table`, or `card` with labels for headers.
    kind: str = "table"

    @property
    def families(self) -> list[str]:
        return [family(row.req_id) for row in self.rows]


@dataclass(frozen=True)
class Column:
    grid: int
    name: str
    values: tuple[str, ...]

    @property
    def named(self) -> str:
        """`strong`, `weak`, `never` or "" for a header that says nothing."""
        key = header_key(self.name)
        if _NEVER.search(key):
            return "never"
        if _STRONG.search(key):
            return "strong"
        return "weak" if _WEAK.search(key) else ""

    @property
    def words(self) -> float:
        """Of a typical cell. Three CJK characters count as a word."""
        counts = []
        for value in self.values:
            cjk = len(_CJK.findall(value))
            counts.append(len(_CJK.sub(" ", value).split()) + cjk / 3)
        return statistics.median(counts) if counts else 0.0

    @property
    def references(self) -> bool:
        """Mostly IDs or file names, so it points elsewhere."""

        def is_reference(value: str) -> bool:
            parts = [part for part in re.split(r"[,;\s]+", value) if part]
            return all(looks_like_id(part) or _FILE_NAME.fullmatch(part) is not None for part in parts)

        return sum(map(is_reference, self.values)) * 2 > len(self.values)

    def is_text(self, min_words: int) -> bool:
        if not self.values or self.references:
            return False
        distinct = len(set(self.values)) / len(self.values)
        return self.words >= min_words and (len(self.values) < 3 or distinct >= MIN_DISTINCT_SHARE)


def _cells(row: TableRow) -> dict[int, str]:
    """The text of each cell by the first grid column it covers."""
    found: dict[int, str] = {}
    seen: set[int] = set()
    for column, index in row.columns or tuple((i, i) for i in range(len(row.cells))):
        if index not in seen:
            seen.add(index)
            found[column] = row.cells[index]
    return found


def _id_column(grid: Sequence[tuple[int, dict[int, str]]]) -> tuple[int, int] | None:
    """(the column of IDs, the first row with one), of the rows with several
    cells: the one with the most distinct IDs, then the leftmost."""
    best: tuple[int, int, int] | None = None
    for column in sorted({column for _, cells in grid for column in cells}):
        ids = [(at, cells[column]) for at, cells in grid if looks_like_id(cells.get(column, ""))]
        if not ids:
            continue
        first = ids[0][0]
        filled = [cells[column] for at, cells in grid if at >= first and cells.get(column)]
        if len(ids) < ID_MIN_SHARE * len(filled):
            continue
        distinct = len({text for _, text in ids})
        if best is None or distinct > best[0]:
            best = (distinct, column, first)
    return None if best is None else (best[1], best[2])


def text_column(columns: Sequence[Column]) -> tuple[Column | None, str]:
    """The column of texts, and why it is doubtful if it is."""
    known = [
        c
        for c in columns
        if (c.named == "strong" and c.is_text(STRONG_MIN_WORDS)) or (c.named == "weak" and c.is_text(MIN_WORDS))
    ]
    if known:
        best = sorted(known, key=lambda c: (c.named != "strong", c.grid))[0]
        longest = max(known, key=lambda c: (c.words, -c.grid))
        return (longest if longest.words >= LONGER * best.words else best), ""
    long = sorted((c for c in columns if c.named != "never" and c.is_text(MIN_WORDS)), key=lambda c: -c.words)
    if long and (len(long) == 1 or long[0].words >= LONGER * long[1].words):
        return long[0], ""
    named = [c for c in columns if c.named in ("strong", "weak") and c.values and not c.references]
    if named:
        return named[0], "its text is short or repeats"
    return None, ""


def other_kind(
    reading_headers: Sequence[str],
    id_name: str,
    strong: bool,
    families: Sequence[str],
    heading: str,
    card: bool = False,
) -> str:
    """Why the table isn't one of requirements, or ""."""
    names = [header_key(name) for name in reading_headers]
    for name in names:
        if _OTHER_HEADERS.search(name):
            return f"a column `{name}`"
    # A card's labels include its version, date and use case as a matter of course.
    if not card and any(re.search(r"\bversion\b", n) for n in names) and any(re.search(r"\b(date|changes?|author)\b", n) for n in names):
        return "it looks like a change history"
    if not card and any(n.startswith("action") for n in names) and any(n in ("due", "by", "who", "assigned to") for n in names):
        return "it looks like a list of actions"
    # A column of requirements outweighs the prefix: `CR` is also "customer requirement".
    others = [] if strong else [f for f in families if f in OTHER_PREFIXES]
    if len(others) * 2 > len(families):
        return f"`{others[0]}` IDs"
    heading_key = header_key(heading)
    if OTHER_HEADINGS.search(heading_key) or (not strong and DOUBTFUL_HEADINGS.search(heading_key)):
        return f"it is under `{heading}`"
    if not strong and not card:
        beside = [n for n in names if n != header_key(id_name)]
        traced = _TRACE_HEADERS
        if "requirement" in header_key(id_name):
            traced = re.compile(traced.pattern + r"|source|module")
        for name in beside:
            if traced.search(name):
                return f"it looks like traceability, with a column `{name}`"
    return ""


def read_requirements(document: str, position: int, table: DocxTable) -> Reading | None:
    """The table as one of requirements, or None if no column holds IDs.
    A table of another kind, or without a text column, says why."""
    rows = table.rows
    # A row merged into one cell is a title or a section, not data.
    grid = [(at, _cells(row)) for at, row in enumerate(rows)]
    grid = [(at, cells) for at, cells in grid if len(cells) > 1]
    found = _id_column(grid)
    if found is None:
        return None
    id_grid, first = found
    above = [cells for at, cells in grid if at < first]
    header = above[-1] if above else None
    data = [(at, cells) for at, cells in grid if at >= first and looks_like_id(cells.get(id_grid, ""))]

    columns = []
    for column in sorted({column for _, cells in data for column in cells} - {id_grid}):
        values = tuple(cells[column].strip() for _, cells in data if cells.get(column, "").strip())
        columns.append(Column(column, " ".join((header or {}).get(column, "").split()), values))
    text, doubt = text_column(columns)

    headers = tuple(" ".join(name.split()) for name in (header or {}).values() if name.strip())
    id_name = " ".join((header or {}).get(id_grid, "").split())
    strong = text is not None and text.named == "strong" and not doubt
    other = other_kind(headers, id_name, strong, [family(cells[id_grid]) for _, cells in data], table.heading)
    if not other and text is None:
        other = "no column holds the text"

    def index(column: int) -> int:
        for at, cells in data:
            if column in cells:
                found_index = rows[at].cell_at(column)
                if found_index is not None:
                    return found_index
        return 0

    text_grid = text.grid if text else -1
    return Reading(
        document=document,
        position=position,
        table=table,
        rows=tuple(Row(cells[id_grid], cells.get(text_grid, "").strip()) for _, cells in data),
        id_name=id_name,
        text_name=text.name if text else "",
        has_header=header is not None,
        id_index=index(id_grid),
        text_index=index(text_grid) if text else 0,
        headers=headers,
        strong=strong,
        passed_over=tuple(
            c.name for c in columns if c.named in ("strong", "weak") and c.name and c is not text
        ),
        other=other,
        doubt=doubt,
        categories=tuple(
            (c.name, value)
            for c in columns
            if header_key(c.name) in ("category", "categories", "type", "kind")
            for value in c.values
            if len(value) <= 40
        ),
    )
