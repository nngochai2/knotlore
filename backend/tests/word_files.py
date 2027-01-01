"""Invented Word files for the upload tests, real and otherwise."""

from __future__ import annotations

import io
import struct
import zipfile

from docx import Document


def word_bytes(*rows: tuple[str, str], paragraph: str = "") -> bytes:
    """A document with one table of (ID, text) rows."""
    document = Document()
    if paragraph:
        document.add_paragraph(paragraph)
    table = document.add_table(rows=0, cols=2)
    for row in rows or (("BR-001", "A booking has one owner."),):
        cells = table.add_row().cells
        cells[0].text, cells[1].text = row
    out = io.BytesIO()
    document.save(out)
    return out.getvalue()


def with_entry(data: bytes, name: str, content: bytes) -> bytes:
    """The zip with one more entry."""
    out = io.BytesIO(data)
    with zipfile.ZipFile(out, "a", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(name, content)
    return out.getvalue()


def declaring_size(data: bytes, name: str, size: int) -> bytes:
    """The zip with a lie in its directory about how long one entry is."""
    patched = bytearray(data)
    at = patched.find(b"PK\x01\x02")
    while at >= 0:
        length = struct.unpack_from("<H", patched, at + 28)[0]
        if patched[at + 46 : at + 46 + length] == name.encode():
            struct.pack_into("<I", patched, at + 24, size)
            return bytes(patched)
        at = patched.find(b"PK\x01\x02", at + 4)
    raise AssertionError(f"no entry {name}")
