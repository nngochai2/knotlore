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
from pathlib import Path
from typing import Any

from docx import Document as DocxDocument
from docx.table import Table, _Cell
from docx.text.paragraph import Paragraph

from app.pipeline.extraction.prose_llm import ProseExtractionError, extract_prose_entities
from app.pipeline.rules.engine import RowRequirement, RuleEngine, TableRow
from app.pipeline.rules.schema import RuleFile, load_rule_file
from app.pipeline.sources.files import find_files
from app.pipeline.sources.ids import document_id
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


class DocxSourceAdapter:
    """Ported from NAA's `DocxRuleParser` (ADR-0001), split across
    `discover`/`load`/`extract` per the `SourceAdapter` protocol. `load()`
    does one pass over the document body (NAA does two — a context pass
    and an items pass) since both need the same per-table id-row check and
    per-row cell reading."""

    source_type = "docx"
    # Raise when the same file and config give different output (#172).
    # 2: empty cells keep their place (#179).
    # 3: rows under one merged ID cell are one requirement (#189).
    parser_version = 3
    # Part of every id (ADR-0044); the pipeline sets an Instance's own.
    source_key = ""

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

    def load(self, doc: SourceDoc) -> LoadedDoc:
        docx_document = DocxDocument(doc.path)

        context_parts: list[str] = []
        requirements: list[RowRequirement] = []
        unread_ids: list[str] = []

        for child in docx_document.element.body:
            tag = _element_tag(child)

            if tag == "p" and self.rule_file.context.include_paragraphs:
                text = Paragraph(child, docx_document).text.strip()
                if text:
                    context_parts.append(text)

            elif tag == "tbl":
                table = Table(child, docx_document)
                table_rows = read_rows(table)[1]

                found = self._engine.requirements_in(table_rows)
                if found is not None:
                    requirements.extend(found)
                    continue
                # What layouts leave unread is for #182 part 3 to report.
                if not self.rule_file.layouts:
                    unread_ids.extend(self._columns_with_unread_ids(table))
                if self.rule_file.context.include_non_br_tables:
                    rows_text = ["  ".join(filter(None, row.cells)) for row in table_rows if any(row.cells)]
                    if rows_text:
                        context_parts.append("\n".join(rows_text))

        return LoadedDoc(
            doc=doc,
            content="\n\n".join(context_parts),
            metadata={"requirements": tuple(requirements), "unread_ids": tuple(dict.fromkeys(unread_ids))},
        )

    def _columns_with_unread_ids(self, table: Table) -> list[str]:
        """What to call each column holding IDs, in a table whose first column
        has none, so nothing in it was read."""
        rows = [[cell.text.strip() for cell in row.cells] for row in table.rows]
        found: list[str] = []
        for column in range(1, max((len(row) for row in rows), default=0)):
            if any(len(row) > column and self._engine.row_matches_id(row[column]) for row in rows):
                header = rows[0][column] if len(rows[0]) > column else ""
                named = header and not self._engine.row_matches_id(header)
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
        # Before prose extraction adds its own: these are the table rows'.
        textless = dict.fromkeys(str(e.properties["req_id"]) for e in entities if not e.properties["body"])

        remarks: list[str] = []
        unread_ids = loaded.metadata["unread_ids"]
        assert isinstance(unread_ids, tuple)
        if unread_ids:
            remarks.append(
                f"IDs in {', '.join(unread_ids)} weren't read: requirement IDs are read from the first column."
            )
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
                # table-row output over one LLM hiccup.
                warning = f"prose extraction failed (rule {prose_extraction.id!r}): {exc}"

        return ExtractionResult(
            doc_id=loaded.doc.doc_id,
            content_hash=loaded.doc.content_hash,
            entities=entities,
            relationships=relationships,
            warning=warning,
            document_warning=" ".join(remarks) or None,
        )
