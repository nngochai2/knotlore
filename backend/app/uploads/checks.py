"""Whether an uploaded file is a Word document that can be read safely (#212).

A `.docx` is a zip, so a small file can unpack to far more than the machine
has. Every entry is unpacked here in small pieces that are counted and thrown
away: the sizes a zip declares can be untrue, and `ZipFile.read` would inflate
past them."""

from __future__ import annotations

import zipfile
from pathlib import Path

from lxml import etree  # type: ignore[import-untyped]

from app.uploads.errors import UploadRefused

# The content type of a .docx's main part: not a template's, nor a .docm's.
_MAIN = "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"
_TYPES = "[Content_Types].xml"
_MAX_ENTRIES = 5000
_CHUNK = 64 * 1024
# What may come before XML's first "<": byte order marks, and the zero bytes
# of UTF-16 and UTF-32.
_BEFORE_XML = b"\xef\xbb\xbf\xfe\xff\x00 \t\r\n"


def check_word_file(path: Path, name: str, *, max_unpacked: int, max_xml: int) -> None:
    """Raises `UploadRefused` for the file at `path`, calling it `name`."""

    def too_big(size: str, setting: str, limit: int) -> UploadRefused:
        return UploadRefused(
            f"{name}: {size} more than {limit // (1024 * 1024)} MB when unpacked. "
            f"Whoever runs the server can raise {setting}.",
            status=413,
        )

    not_word = UploadRefused(f"{name} isn't a Word document (.docx).")
    if not zipfile.is_zipfile(path):
        raise UploadRefused(f"{name} is password-protected, or not a .docx file.")
    try:
        with zipfile.ZipFile(path) as archive:
            entries = archive.infolist()
            if len(entries) > _MAX_ENTRIES:
                raise UploadRefused(f"{name} has too many parts to be a Word document.")
            # Others inflate a whole input block at once, however little is
            # asked for, so nothing below would bound them. Word writes these two.
            if any(entry.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED) for entry in entries):
                raise not_word
            # Cheap, and enough for an honest file.
            if sum(entry.file_size for entry in entries) > max_unpacked:
                raise too_big("it holds", "KNOTLORE_UPLOAD_MAX_UNPACKED_MB", max_unpacked)
            unpacked = xml = 0
            for entry in entries:
                is_xml: bool | None = None
                # Reading to the end checks the CRC, which a wrong size fails.
                with archive.open(entry) as part:
                    while chunk := part.read(_CHUNK):
                        if is_xml is None:
                            start = chunk.lstrip(_BEFORE_XML)
                            is_xml = not start or start.startswith(b"<")
                        unpacked += len(chunk)
                        xml += len(chunk) if is_xml else 0
                        if unpacked > max_unpacked:
                            raise too_big("it holds", "KNOTLORE_UPLOAD_MAX_UNPACKED_MB", max_unpacked)
                        if xml > max_xml:
                            raise too_big("its text and layout hold", "KNOTLORE_UPLOAD_MAX_XML_MB", max_xml)
            if _TYPES not in archive.namelist():
                raise not_word
            parser = etree.XMLParser(resolve_entities=False, no_network=True)
            types = etree.fromstring(archive.read(_TYPES), parser)
            if not any(child.get("ContentType") == _MAIN for child in types):
                raise not_word
    except UploadRefused:
        raise
    except OSError:
        # The server's disk, not the file: let it be reported as such.
        raise
    except Exception as exc:
        raise UploadRefused(f"{name} couldn't be read. The file may be damaged.") from exc
