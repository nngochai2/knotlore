"""Writes one Word file of the test set, and notes the requirements put into it.

A file is described as calls on a `Writer`, in reading order. Each call that
writes a requirement records its ID and text, so a file and its expected result
come from the same line. Calls without that record nothing: whatever they write
is not a requirement, however much it looks like one.

The text recorded follows the conventions in README.md.
"""

from __future__ import annotations

import io
import zipfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.text.paragraph import Paragraph

# A table cell merged with the one above it, or with the one to its left.
UP = object()
LEFT = object()

# The numbering definition Word's automatic numbers come from; unused by the default template.
_NUMBERING_ID = 90
_NUMBERING_LEVELS = 3
_FIXED_TIME = datetime(2026, 1, 1)


@dataclass(frozen=True)
class Section:
    """A table row that is one cell across all columns: a section title."""

    text: str


@dataclass(frozen=True)
class Spec:
    """One file: where it goes in its set, its layout, and what writes it."""

    path: str
    layout: str
    write: Callable[[Writer], None]
    language: str = "en"


class Writer:
    def __init__(self) -> None:
        self._document = Document()
        self.requirements: list[dict[str, str]] = []
        self._counters: list[int] = []

    def _expect(self, req_id: str, text: str) -> None:
        self.requirements.append({"id": req_id, "text": text})

    def heading(self, text: str, level: int = 1) -> None:
        self._document.add_heading(text, level=level)

    def para(self, text: str) -> None:
        self._document.add_paragraph(text)

    def bullets(self, *items: str) -> None:
        for item in items:
            self._document.add_paragraph(item, style="List Bullet")

    def table(
        self,
        header: Sequence[str] | None,
        rows: Sequence[Sequence[Any] | Section],
        read: tuple[int, int] | None = None,
    ) -> None:
        """A table. `read` is (ID column, text column) when its rows are
        requirements. A row whose ID cell is `UP` continues the one above."""
        all_rows = ([header] if header else []) + list(rows)
        width = max(len(row) for row in all_rows if not isinstance(row, Section))
        table = self._document.add_table(rows=len(all_rows), cols=width, style="Table Grid")
        merges: list[tuple[tuple[int, int], tuple[int, int]]] = []
        for r, row in enumerate(all_rows):
            if isinstance(row, Section):
                table.cell(r, 0).text = row.text
                merges.append(((r, 0), (r, width - 1)))
                continue
            assert len(row) == width, row
            for c, value in enumerate(row):
                if value is UP:
                    merges.append(((r - 1, c), (r, c)))
                elif value is LEFT:
                    merges.append(((r, c - 1), (r, c)))
                else:
                    table.cell(r, c).text = value
        for first, last in merges:
            table.cell(*first).merge(table.cell(*last))

        if read is None:
            return
        id_column, text_column = read
        for row in rows:
            if isinstance(row, Section):
                continue
            req_id, text = row[id_column], row[text_column]
            if req_id is UP:
                previous = self.requirements[-1]
                previous["text"] = f"{previous['text']}\n{text}"
            else:
                self._expect(req_id, text)

    def card(self, rows: Sequence[tuple[str, str]], req_id: str, text: str) -> None:
        """A small two-column table holding one requirement."""
        assert any(value == text for _, value in rows), text
        self.table(None, rows)
        self._expect(req_id, text)

    def requirement_heading(
        self, req_id: str, heading: str, title: str, body: Sequence[str], level: int = 2
    ) -> None:
        """A requirement written as a heading (`heading`, which holds the ID
        and `title`) with its text in the paragraphs below."""
        assert req_id in heading and title in heading, heading
        self.heading(heading, level)
        for paragraph in body:
            self.para(paragraph)
        self._expect(req_id, "\n".join([title, *body]))

    def numbered(self, number: str, text: str, mark: str = "") -> None:
        """A paragraph whose number is typed: `3.2.1 The system shall…`."""
        self.para(f"{number}{mark} {text}")
        self._expect(number, text)

    def item(self, req_id: str, written: str, text: str, style: str = "List Bullet") -> None:
        """A list item; `written` is the whole line, ID included."""
        assert req_id in written and written.endswith(text), written
        self._document.add_paragraph(written, style=style)
        self._expect(req_id, text)

    def inline(self, req_id: str, sentence: str) -> None:
        """A requirement whose ID sits inside its sentence."""
        assert req_id in sentence, sentence
        self.para(sentence)
        self._expect(req_id, sentence)

    def auto_numbered(self, level: int, text: str, heading: bool = False, requirement: bool = False) -> None:
        """A paragraph Word numbers itself (`1.`, `1.1`, `1.1.1`): the number
        is in the file's numbering settings, not in the paragraph's text."""
        if not self._counters:
            self._define_numbering()
            self._counters = [0] * _NUMBERING_LEVELS
        self._counters[level] += 1
        self._counters[level + 1 :] = [0] * (_NUMBERING_LEVELS - level - 1)
        paragraph: Paragraph = (
            self._document.add_heading(text, level=level + 1) if heading else self._document.add_paragraph(text)
        )
        numbering = paragraph._p.get_or_add_pPr().get_or_add_numPr()
        numbering.get_or_add_ilvl().val = level
        numbering.get_or_add_numId().val = _NUMBERING_ID
        if requirement:
            self._expect(".".join(str(n) for n in self._counters[: level + 1]), text)

    def _define_numbering(self) -> None:
        def element(tag: str, **attributes: str) -> Any:
            made = OxmlElement(f"w:{tag}")
            for name, value in attributes.items():
                made.set(qn(f"w:{name}"), value)
            return made

        numbering = self._document.part.numbering_part.element
        abstract = element("abstractNum", abstractNumId=str(_NUMBERING_ID))
        for level in range(_NUMBERING_LEVELS):
            lvl = element("lvl", ilvl=str(level))
            pattern = ".".join(f"%{i + 1}" for i in range(level + 1))
            lvl.append(element("start", val="1"))
            lvl.append(element("numFmt", val="decimal"))
            lvl.append(element("lvlText", val=pattern))
            lvl.append(element("lvlJc", val="left"))
            abstract.append(lvl)
        first_num = numbering.find(qn("w:num"))
        if first_num is None:
            numbering.append(abstract)
        else:
            first_num.addprevious(abstract)
        num = element("num", numId=str(_NUMBERING_ID))
        num.append(element("abstractNumId", val=str(_NUMBERING_ID)))
        numbering.append(num)

    def to_bytes(self) -> bytes:
        """The .docx file. The same calls always give the same bytes (on one
        zlib): no clock reaches the properties or the zip entries."""
        properties = self._document.core_properties
        properties.author = properties.last_modified_by = "Knotlore test set"
        properties.created = properties.modified = _FIXED_TIME
        properties.revision = 1
        saved = io.BytesIO()
        self._document.save(saved)
        fixed = io.BytesIO()
        with zipfile.ZipFile(saved) as source, zipfile.ZipFile(fixed, "w") as target:
            for name in source.namelist():
                entry = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
                entry.compress_type = zipfile.ZIP_DEFLATED
                target.writestr(entry, source.read(name))
        return fixed.getvalue()
