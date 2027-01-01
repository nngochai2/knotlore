"""Only real Word files are kept, judged by what is in them (#212)."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest

from app.uploads.checks import check_word_file
from app.uploads.errors import UploadRefused
from word_files import declaring_size, with_entry, word_bytes

MB = 1024 * 1024


def check(tmp_path: Path, data: bytes, unpacked: int = 20 * MB, xml: int = 10 * MB) -> None:
    path = tmp_path / "upload"
    path.write_bytes(data)
    check_word_file(path, "Spec.docx", max_unpacked=unpacked, max_xml=xml)


def refused(tmp_path: Path, data: bytes, **limits: int) -> str:
    with pytest.raises(UploadRefused) as refusal:
        check(tmp_path, data, **limits)
    message = str(refusal.value)
    assert "Spec.docx" in message
    assert str(tmp_path) not in message
    return message


def test_a_word_document_passes(tmp_path):
    check(tmp_path, word_bytes())


# A password-protected .docx is an OLE file, not a zip.
@pytest.mark.parametrize("data", [b"", b"plain text", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 600])
def test_what_is_no_zip_is_password_protected_or_not_a_docx(tmp_path, data):
    assert "password-protected, or not a .docx file" in refused(tmp_path, data)


def test_another_zip_is_refused(tmp_path):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        archive.writestr("notes.txt", "hello")

    assert "isn't a Word document" in refused(tmp_path, out.getvalue())


def test_a_macro_document_renamed_to_docx_is_refused(tmp_path):
    source = zipfile.ZipFile(io.BytesIO(word_bytes()))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        for info in source.infolist():
            content = source.read(info)
            if info.filename == "[Content_Types].xml":
                content = content.replace(
                    b"application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml",
                    b"application/vnd.ms-word.document.macroEnabled.main+xml",
                )
            archive.writestr(info.filename, content)

    assert "isn't a Word document" in refused(tmp_path, out.getvalue())


def test_too_much_when_unpacked_is_refused(tmp_path):
    bomb = with_entry(word_bytes(), "word/media/image1.png", b"\x89PNG" + bytes(3 * MB))

    assert len(bomb) < MB
    assert "KNOTLORE_UPLOAD_MAX_UNPACKED_MB" in refused(tmp_path, bomb, unpacked=2 * MB)


# XML is what costs memory when a run parses it, whatever the entry is called.
@pytest.mark.parametrize("name", ["word/extra.xml", "word/media/image1.png"])
def test_too_much_xml_is_refused(tmp_path, name):
    bomb = with_entry(word_bytes(), name, b"\xef\xbb\xbf  <a>" + b"<b/>" * MB + b"</a>")

    assert "KNOTLORE_UPLOAD_MAX_XML_MB" in refused(tmp_path, bomb, xml=2 * MB)


def test_images_do_not_count_as_xml(tmp_path):
    check(tmp_path, with_entry(word_bytes(), "word/media/image1.png", b"\x89PNG" + bytes(3 * MB)), xml=2 * MB)


def test_a_lie_about_an_entry_s_size_is_refused(tmp_path):
    bomb = with_entry(word_bytes(), "word/media/image1.png", b"\x89PNG" + bytes(8 * MB))

    assert "damaged" in refused(tmp_path, declaring_size(bomb, "word/media/image1.png", 10), unpacked=2 * MB)


def test_a_cut_off_file_is_refused(tmp_path):
    data = word_bytes()

    refused(tmp_path, data[: len(data) // 2])


def test_too_many_parts_are_refused(tmp_path):
    out = io.BytesIO(word_bytes())
    with zipfile.ZipFile(out, "a") as archive:
        for n in range(5001):
            archive.writestr(f"x/{n}", b"")

    assert "too many parts" in refused(tmp_path, out.getvalue())


# bzip2 and LZMA inflate a whole input block at once, whatever is asked for, so
# reading in pieces doesn't bound the memory. Word writes neither.
@pytest.mark.parametrize("method", [zipfile.ZIP_BZIP2, zipfile.ZIP_LZMA])
def test_compression_that_cannot_be_read_in_pieces_is_refused_unread(tmp_path, monkeypatch, method):
    out = io.BytesIO(word_bytes())
    with zipfile.ZipFile(out, "a", method) as archive:
        archive.writestr("word/media/image1.png", bytes(MB))

    def opened(*args, **kwargs):
        raise AssertionError("an entry was unpacked")

    monkeypatch.setattr(zipfile.ZipFile, "open", opened)

    assert "isn't a Word document" in refused(tmp_path, out.getvalue())
