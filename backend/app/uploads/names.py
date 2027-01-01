"""What an uploaded file may be called (#212).

A name that isn't safe is refused, never rewritten: it decides the document's
id (ADR-0044), and a person looks for the file by the name they gave it."""

from __future__ import annotations

import unicodedata

from app.uploads.errors import UploadRefused

EXTENSION = ".docx"
# A file name is at most 255 bytes on Linux; the rest is room for the store.
MAX_BYTES = 240
# Characters Windows refuses, and both separators.
_FORBIDDEN = frozenset('/\\<>:"|?*')
# Names Windows reads as devices, whatever follows the first dot.
_DEVICES = frozenset(
    ["con", "prn", "aux", "nul", "conin$", "conout$"]
    + [f"{port}{n}" for port in ("com", "lpt") for n in "0123456789¹²³"]
)


def safe_name(sent: str) -> str:
    """The name to store the file under: NFC, with a lower-case extension,
    which is the only one a run finds where case matters."""
    name = unicodedata.normalize("NFC", sent)

    def refuse(reason: str) -> UploadRefused:
        shown = "".join(c for c in name[:80] if c.isprintable())
        return UploadRefused(f"{shown!r} can't be used as a file name: {reason}.")

    if name[-len(EXTENSION) :].lower() != EXTENSION:
        raise refuse("only Word files ending in .docx are taken")
    stem = name[: -len(EXTENSION)]
    if not stem:
        raise refuse("it has nothing before .docx")
    # Categories C*: control, format, unassigned and surrogate code points.
    if any(c in _FORBIDDEN or unicodedata.category(c).startswith("C") for c in name):
        raise refuse('it has a character such as / \\ : * ? " < > |, or one that can\'t be seen')
    if name.startswith("."):
        raise refuse("it starts with a dot")
    if name.startswith("~$"):
        raise refuse("this is Word's lock file for an open document, not the document")
    if name.split(".", 1)[0].rstrip(" ").casefold() in _DEVICES:
        raise refuse("Windows keeps this name for a device")
    if len(name.encode()) > MAX_BYTES:
        raise refuse("it is too long")
    return stem + EXTENSION


def name_key(name: str) -> str:
    """Two names with one key are the same file."""
    return unicodedata.normalize("NFC", unicodedata.normalize("NFC", name).casefold())
