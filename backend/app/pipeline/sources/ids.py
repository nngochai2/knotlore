"""Document ids and source keys for the folder sources (ADR-0044)."""

from __future__ import annotations

import hashlib
import os


# The folder sources that ran before there were source keys, so two of their
# Instances can share ids: the only ones `split-ids` looks at.
SOURCES_FROM_BEFORE_KEYS: frozenset[str] = frozenset({"obsidian", "docx"})

# The sources whose `source_path` is a folder, so two spellings of it are one
# path. Symlinks aren't resolved. One added now has keys from its first run, so
# it belongs here only.
FOLDER_SOURCES: frozenset[str] = SOURCES_FROM_BEFORE_KEYS | {"git"}


def _short_sha1(data: bytes) -> str:
    return hashlib.sha1(data).hexdigest()[:16]


def document_id(source_key: str, relative_path: str) -> str:
    """The key hashed with the path relative to the source folder. With no
    key, the path alone, as before keys."""
    text = f"{source_key}\0{relative_path}" if source_key else relative_path
    return _short_sha1(text.encode())


def entry_id(kind: str, doc_id: str, name: str) -> str:
    """The id of a node for something a document contains: a requirement
    (by its `req_id`) or an entity found in prose (by its name)."""
    return _short_sha1(f"{kind}::{doc_id}::{name}".encode())


def _ignores_case(path: str) -> bool:
    """Whether the file system reads `path` in another case as the same file,
    judged by its nearest existing part that has letters."""
    while path != os.path.dirname(path):
        parent, name = os.path.split(path)
        if name.swapcase() != name and os.path.exists(path):
            swapped = os.path.join(parent, name.swapcase())
            return os.path.exists(swapped) and os.path.samefile(path, swapped)
        path = parent
    return False


def canonical_path(path: str) -> str:
    """One spelling per folder: absolute and normalised, symlinks not
    resolved, case-folded where the file system ignores case."""
    full = os.path.normcase(os.path.abspath(path))
    return full.casefold() if _ignores_case(full) else full


def default_source_key(canonical: str, n: int = 1) -> str:
    """The key a folder gets unless one is remembered. `n` above 1 is for a
    path whose earlier keys are in use elsewhere."""
    return _short_sha1(os.fsencode(canonical if n == 1 else f"{canonical}\0{n}"))
