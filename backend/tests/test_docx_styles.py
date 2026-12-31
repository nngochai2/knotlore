"""Which paragraphs are headings. A document's styles are resolved once each,
so these check that every paragraph still gets its own answer.

Every document here is invented and built in `tmp_path`.
"""

from __future__ import annotations

from typing import Any

from docx import Document as DocxDocument
from docx.document import Document
from docx.enum.style import WD_STYLE_TYPE
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

from app.pipeline.rules.engine import Line
from app.pipeline.sources.docx import body_blocks


def _set_outline_level(element: Any, level: int) -> None:
    outline = OxmlElement("w:outlineLvl")
    outline.set(qn("w:val"), str(level))
    element.get_or_add_pPr().append(outline)


def _style(document: Document, name: str, level: int | None = None, base: str | None = None) -> None:
    style: Any = document.styles.add_style(name, WD_STYLE_TYPE.PARAGRAPH)
    if base is not None:
        style.base_style = document.styles[base]
    if level is not None:
        _set_outline_level(style.element, level)


def _levels(document: Document) -> list[int | None]:
    return [block.level for block in body_blocks(document) if isinstance(block, Line)]


def test_a_style_takes_the_level_of_the_style_it_is_based_on() -> None:
    document = DocxDocument()
    _style(document, "Chapter", level=2)
    _style(document, "Appendix", base="Chapter")
    _style(document, "Annex", base="Appendix")
    for style in ("Annex", "Normal", "Annex", "Chapter", "Appendix"):
        document.add_paragraph("Invented", style=style)

    assert _levels(document) == [2, None, 2, 2, 2]


def test_a_paragraphs_own_level_is_over_its_styles_and_only_its_own() -> None:
    document = DocxDocument()
    _style(document, "Chapter", level=2)
    for _ in range(3):
        document.add_paragraph("Invented", style="Chapter")
    _set_outline_level(document.paragraphs[0]._p, 0)
    _set_outline_level(document.paragraphs[1]._p, 9)  # Word's "body text"

    assert _levels(document) == [0, None, 2]


def test_a_paragraph_naming_a_style_the_document_lacks_is_body_text() -> None:
    document = DocxDocument()
    for _ in range(2):
        document.add_paragraph("Invented")
        document.paragraphs[-1]._p.style = "NoSuchStyle"
    document.add_paragraph("Invented", style="Heading 1")

    assert _levels(document) == [None, None, 0]


def test_one_documents_styles_say_nothing_about_the_next() -> None:
    first, second = DocxDocument(), DocxDocument()
    for document, level in ((first, 1), (second, 3)):
        _style(document, "Chapter", level=level)
        document.add_paragraph("Invented", style="Chapter")

    assert [_levels(first), _levels(second)] == [[1], [3]]
