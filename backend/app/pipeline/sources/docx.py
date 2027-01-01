"""Docx source adapter (spec §4.1, §7; ADR-0001, ADR-0006).

Owns all python-docx-specific mechanics — opening a `.docx` file, walking
its body for paragraphs vs. tables, and reading each table row as one text
per cell (`read_rows`). Row matching and extraction
(id/title/category/named-extraction logic) is delegated to
`pipeline/rules/engine.py`, ported from NAA's `DocxRuleParser`
(`NAA/webapp/src/docx_generic_parser.py`, ADR-0001).

Only the generic parent-link path is lifted: a requirement item may carry
one optional `parent_node_id` (see `RuleEngine.apply`). This adapter
doesn't supply one — Loom's core has no document-hierarchy concept
(NAA's project-specific `Flow -> UseCase -> Document` tree is deliberately
not part of it, ADR-0006); a caller wanting that structure builds it at
the rule-config level instead.
"""

from __future__ import annotations

import hashlib
import re
import sys
from dataclasses import dataclass, field, replace
from functools import partial
from io import BytesIO
from pathlib import Path
from typing import Any
from zipfile import BadZipFile

from docx import Document as DocxDocument
from docx.oxml.ns import qn
from docx.table import Table, _Cell
from docx.text.paragraph import Paragraph

from app.pipeline.extraction.prose_llm import ProseExtractionError, extract_prose_entities
from app.pipeline.rules.engine import Block, Line, Memo, Requirement, RuleEngine, TableRow, written_id
from app.pipeline.rules.schema import RuleFile, load_rule_file
from app.pipeline.rules.unread import BodyTable, find_unread
from app.pipeline.sources.base import UnreadableDocumentError
from app.pipeline.sources.files import find_files
from app.pipeline.sources.ids import document_id
from app.pipeline.sources.kept import Session
from app.pipeline.types import ExtractionResult, LoadedDoc, SourceDoc

load_config = load_rule_file


def read_table(table: Table) -> tuple[int, list[tuple[str, ...]]]:
    """(how many leading columns were left out, one text per cell of each row)."""
    skipped, rows = read_rows(table)
    return skipped, [row.cells for row in rows]


def read_rows(table: Table) -> tuple[int, list[TableRow]]:
    """`read_table`, with which underlying cell and which grid column each
    text is in.

    Empty cells are kept, so a cell's position says which column it is in
    (#179). Only leading columns that are empty in every row are left out: a
    spacer before the IDs, which no text can shift out of."""
    table_rows = [(row.grid_cols_before, row.cells) for row in table.rows]
    leading = (
        next((i for i, cell in enumerate(cells) if cell.text.strip()), None) for _, cells in table_rows
    )
    skipped = min((i for i in leading if i is not None), default=0)
    return skipped, [_row(before, cells, skipped) for before, cells in table_rows]


def _row(before: int, cells: tuple[_Cell, ...], skipped: int) -> TableRow:
    """python-docx lists a merged cell once for every grid column it spans:
    those are the same underlying cell and are read once. Separate cells with
    equal text stay separate. A vertically merged cell is the same underlying
    cell in every row it spans."""
    texts: list[str] = []
    keys: list[object] = []
    columns: list[tuple[int, int]] = []
    for column, cell in enumerate(cells[skipped:], start=before + skipped):
        if not keys or cell._tc is not keys[-1]:
            texts.append(cell.text.strip())
            keys.append(cell._tc)
        columns.append((column, len(texts) - 1))
    return TableRow(cells=tuple(texts), keys=tuple(keys), columns=tuple(columns))


def _element_tag(child: Any) -> str:
    tag: str = child.tag
    return tag.split("}")[-1] if "}" in tag else tag


# The outline level Word gives to text that is not a heading.
_BODY_TEXT = 9
# Word's own heading styles are headings even where a file leaves their
# outline level out; the number in the name then says it (ADR-0049).
_HEADING_STYLE = re.compile(r"heading ([1-9])", re.IGNORECASE)


def _outline_level(element: Any) -> int | None:
    """The `w:outlineLvl` of a paragraph or paragraph style, if it sets one."""
    found = element.find(f"{qn('w:pPr')}/{qn('w:outlineLvl')}")
    value = None if found is None else found.get(qn("w:val"))
    return int(value) if value is not None and value.isdecimal() else None


# A document's styles by id, once each: resolving a paragraph's again for every
# paragraph was most of the time a folder took to read.
Styles = dict[str | None, tuple[bool, int | None]]


def _style_of(paragraph: Paragraph, styles: Styles) -> tuple[bool, int | None]:
    style_id = paragraph._p.style
    if style_id not in styles:
        styles[style_id] = _resolved_style(paragraph)
    return styles[style_id]


def _resolved_style(paragraph: Paragraph) -> tuple[bool, int | None]:
    """(whether the paragraph's style is a table of contents one, the outline
    level the style or one it is based on sets, or else the level of a built-in
    heading style among them)."""
    try:
        style: Any = paragraph.style
        if style is None:
            return False, None
        contents = (style.name or "").lower().startswith("toc")
        level: int | None = None
        named: int | None = None
        seen: set[str] = set()
        while style is not None and level is None and style.style_id not in seen:
            seen.add(style.style_id)
            level = _outline_level(style.element)
            heading = _HEADING_STYLE.fullmatch(style.name or "")
            if heading and named is None:
                named = int(heading.group(1)) - 1
            style = style.base_style
    except Exception:
        # A file with a styles part python-docx can't use raises here, and
        # whatever it raises, the document's paragraphs can still be read.
        return False, None
    return contents, named if level is None else level


def _line(paragraph: Paragraph, styles: Styles) -> Line:
    """The paragraph as the rules see it. A table of contents only repeats
    lines from elsewhere, so it is empty to them."""
    contents, level = _style_of(paragraph, styles)
    if contents:
        return Line("")
    own = _outline_level(paragraph._p)
    if own is not None:
        level = own
    return Line(paragraph.text, None if level == _BODY_TEXT else level)


@dataclass(frozen=True)
class Paragraphed:
    line: Line
    # The paragraph's own text, which a table of contents line hides from the rules.
    text: str


@dataclass(frozen=True)
class Tabled:
    # The nearest heading above it.
    heading: str
    rows: list[TableRow]
    # How many leading cells `rows` leaves out, which are empty in every row.
    left_out: int

    def grid(self) -> list[list[str]]:
        """Every cell of each row as python-docx lists them, a merged one once
        for each column it spans."""
        return [[""] * self.left_out + [row.cells[index] for _, index in row.columns] for row in self.rows]


@dataclass(frozen=True)
class Parsed:
    """A document's body as it was read, which no rule has touched. Kept
    between previews, so nothing in it may be changed, or refer to the file's
    XML, which would keep all of it in memory."""

    body: tuple[Paragraphed | Tabled, ...]
    # What the rules read from it before, for picking cells (#184).
    memo: Memo = field(default_factory=Memo, compare=False)

    def blocks(self) -> list[Line | tuple[str, list[TableRow]]]:
        return [part.line if isinstance(part, Paragraphed) else (part.heading, part.rows) for part in self.body]


def parse(document: Any) -> Parsed:
    found: list[Paragraphed | Tabled] = []
    heading = ""
    styles: Styles = {}
    for child in document.element.body:
        tag = _element_tag(child)
        if tag == "p":
            paragraph = Paragraph(child, document)
            line = _line(paragraph, styles)
            text = paragraph.text
            # One string where they are the same, which is nearly always.
            found.append(Paragraphed(line, line.text if text == line.text else text))
            if line.level is not None and line.text.strip():
                heading = " ".join(line.text.split())
        elif tag == "tbl":
            skipped, rows = read_rows(Table(child, document))
            # The same cell keeps one key, but the key is no longer the cell.
            keys: dict[object, object] = {}
            rows = [replace(row, keys=tuple(keys.setdefault(key, object()) for key in row.keys)) for row in rows]
            found.append(Tabled(heading, rows, skipped))
    return Parsed(tuple(found))


def body_blocks(document: Any) -> list[Line | tuple[str, list[TableRow]]]:
    """The document's body as the rules see it: its paragraphs, and each table
    with the nearest heading above it."""
    return parse(document).blocks()


def size_of(parsed: Parsed) -> int:
    """About how many bytes `parsed` takes."""
    seen: set[int] = set()
    waiting: list[object] = [parsed.body]
    total = 0
    while waiting:
        item = waiting.pop()
        if id(item) in seen:
            continue
        seen.add(id(item))
        total += sys.getsizeof(item)
        if isinstance(item, (tuple, list)):
            waiting.extend(item)
        elif isinstance(item, (Paragraphed, Tabled, Line, TableRow)):
            total += sys.getsizeof(item.__dict__)
            waiting.extend(item.__dict__.values())
    return total


class DocxSourceAdapter:
    """Ported from NAA's `DocxRuleParser` (ADR-0001), split across
    `discover`/`load`/`extract` per the `SourceAdapter` protocol. `load()`
    does one pass over the document body (NAA does two — a context pass
    and an items pass); what the rules don't read from it is the context."""

    source_type = "docx"
    # Raise when the same file and config give different output (#172).
    # 2: empty cells keep their place (#179).
    # 3: rows under one merged ID cell are one requirement (#189).
    parser_version = 3
    # Part of every id (ADR-0044); the pipeline sets an Instance's own.
    source_key = ""
    # Set by a preview to keep what it reads for the next one (#222). A run
    # leaves it unset, and keeps nothing.
    kept: Session[Parsed] | None = None

    def __init__(self, rule_file: RuleFile):
        self.rule_file = rule_file
        self._engine = RuleEngine(rule_file)

    def discover(self, source_path: str) -> list[SourceDoc]:
        root = Path(source_path)
        docs: list[SourceDoc] = []
        for f in find_files(source_path, "*.docx"):
            if f.name.startswith("~$"):
                continue  # Word's transient lock file for an open document
            relative_path = f.relative_to(root)
            # .as_posix() (not str()) so doc_id is stable across OSes, same
            # reasoning as ObsidianSourceAdapter.discover().
            doc_id = document_id(self.source_key, relative_path.as_posix())
            content_hash = hashlib.md5(f.read_bytes()).hexdigest()
            docs.append(
                SourceDoc(
                    doc_id=doc_id,
                    path=str(f),
                    content_hash=content_hash,
                    label=relative_path.as_posix(),
                )
            )
        return docs

    def parsed(self, doc: SourceDoc) -> tuple[SourceDoc, Parsed]:
        """The document's body, and `doc` with the hash of what that was read
        from."""
        if self.kept is not None and (found := self.kept.get(doc.content_hash)) is not None:
            return doc, found
        try:
            data = Path(doc.path).read_bytes()
            # What is read, if the file changed since it was listed (#212).
            doc = replace(doc, content_hash=hashlib.md5(data).hexdigest())
            docx_document = DocxDocument(BytesIO(data))
        except Exception as exc:
            # For the run's details, which name the file: read from memory,
            # the library can't.
            cause = type(exc)(f"{exc} ({doc.path})") if isinstance(exc, BadZipFile) else exc
            raise UnreadableDocumentError(
                "This file couldn't be opened as a Word document. It may be damaged, or not a .docx file."
            ) from cause
        parsed = parse(docx_document)
        if self.kept is not None:
            self.kept.put(doc.content_hash, parsed, size_of(parsed))
        return doc, parsed

    def load(self, doc: SourceDoc) -> LoadedDoc:
        doc, parsed = self.parsed(doc)

        blocks: list[Block] = []
        # What each block is as context, if it isn't read.
        as_context: list[str] = []
        tables: list[tuple[int, Tabled]] = []
        body_tables: list[BodyTable] = []

        for part in parsed.body:
            if isinstance(part, Paragraphed):
                context = self.rule_file.context.include_paragraphs
                as_context.append(part.text.strip() if context else "")
                blocks.append(part.line if self.rule_file.layouts else Line(""))
            else:
                rows_text: list[str] = []
                if self.rule_file.context.include_non_br_tables:
                    rows_text = ["  ".join(filter(None, row.cells)) for row in part.rows if any(row.cells)]
                tables.append((len(blocks), part))
                above = partial(str, part.heading)
                body_tables.append(BodyTable(len(blocks), len(body_tables) + 1, above, part.rows))
                as_context.append("\n".join(rows_text))
                blocks.append(part.rows)

        reading = self._engine.read(blocks)

        unread = find_unread(self._engine, blocks, body_tables, reading)
        remarks = list(unread.remarks)
        # The warning a rule file without layouts has had since #179.
        if not self.rule_file.layouts:
            read = {requirement.req_id for requirement in reading.requirements}
            columns: list[str] = []
            for at, table in tables:
                if at not in reading.used:
                    columns.extend(self._columns_with_unread_ids(table.grid(), read))
            if columns:
                remarks.append(
                    f"IDs in {', '.join(dict.fromkeys(columns))} weren't read: "
                    "requirement IDs are read from the first column."
                )

        content = "\n\n".join(text for at, text in enumerate(as_context) if text and at not in reading.used)
        return LoadedDoc(
            doc=doc,
            content=content,
            metadata={
                "requirements": reading.requirements,
                "unread_remarks": tuple(remarks),
                "unread_tables": unread.tables,
                "unread_ids": unread.ids,
            },
        )

    def _columns_with_unread_ids(self, rows: list[list[str]], read: set[str]) -> list[str]:
        """What to call each column holding IDs not read elsewhere, in a table
        whose first column has none, so nothing in it was read."""
        found: list[str] = []
        for column in range(1, max((len(row) for row in rows), default=0)):
            matches = (self._engine.id_match(row[column]) for row in rows if len(row) > column)
            if any(match and written_id(match, self.rule_file.id_format) not in read for match in matches):
                header = rows[0][column] if len(rows[0]) > column else ""
                named = header and not self._engine.id_match(header)
                found.append(f'column {column + 1} ("{header}")' if named else f"column {column + 1}")
        return found

    def extract(self, loaded: LoadedDoc, config: Any) -> ExtractionResult:
        # `config` is unused: this adapter's rule file is bound at
        # construction, same as ObsidianSourceAdapter's `config` parameter.
        requirements = loaded.metadata["requirements"]
        assert isinstance(requirements, tuple)

        source_file = Path(loaded.doc.path).name
        extracted = self._engine.build(requirements, doc_id=loaded.doc.doc_id, source_file=source_file)
        entities, relationships = extracted.entities, extracted.relationships
        # Before prose extraction adds its own: these are the rules'.
        textless = dict.fromkeys(str(e.properties["req_id"]) for e in entities if not e.properties["body"])

        unread_remarks = loaded.metadata["unread_remarks"]
        unread_tables = loaded.metadata["unread_tables"]
        unread_ids = loaded.metadata["unread_ids"]
        assert isinstance(unread_remarks, tuple) and isinstance(unread_tables, tuple)
        assert isinstance(unread_ids, tuple)
        remarks: list[str] = list(unread_remarks)
        if textless:
            remarks.append(f"No text for {', '.join(textless)}.")
        if extracted.repeated:
            verb = "is" if len(extracted.repeated) == 1 else "are"
            remarks.append(
                f"{', '.join(extracted.repeated)} {verb} written more than once. Only one of each was kept."
            )

        warning: str | None = None
        prose_extraction = self.rule_file.context.prose_extraction
        if prose_extraction.enabled:
            try:
                prose_entities, prose_relationships = extract_prose_entities(
                    loaded.content,
                    prose_extraction,
                    doc_id=loaded.doc.doc_id,
                    source_file=source_file,
                )
                entities = entities + prose_entities
                relationships = relationships + prose_relationships
            except ProseExtractionError as exc:
                # Partial success (ADR-0022, issue #20): the regex-derived
                # entities/relationships above still get returned and
                # written; this doc is neither `failed` nor missing its
                # rule-read output over one LLM hiccup.
                warning = f"prose extraction failed (rule {prose_extraction.id!r}): {exc}"

        return ExtractionResult(
            doc_id=loaded.doc.doc_id,
            content_hash=loaded.doc.content_hash,
            entities=entities,
            relationships=relationships,
            warning=warning,
            document_warning=" ".join(remarks) or None,
            unread_tables=unread_tables,
            unread_ids=unread_ids,
            # Rules without layouts look for little, so silence says nothing.
            unread=True if unread_remarks else (False if self.rule_file.layouts else None),
        )
