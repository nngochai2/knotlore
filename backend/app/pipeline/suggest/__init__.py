"""Deterministic config suggestions (#153, ADR-0046).

`suggest_config` reads a sample of a folder, read-only and within `Limits`,
and hands it to the source type's pure suggester (`obsidian.py`, `docx.py`).
The same folder always gives the same result. Nothing is written: the draft
is saved, if at all, through the Configs API after the user reviews it.

A folder that is missing, unreadable or holds no documents raises the
errors a run raises (`SourceNotFoundError`, `SourceUnavailableError`,
`EmptyFolderError`), so the API can give the same messages and hints.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path
from typing import Any

from docx import Document as DocxDocument

from app.pipeline.rules.engine import Line
from app.pipeline.sources.docx import body_blocks
from app.pipeline.sources.files import find_files
from app.pipeline.suggest.docx import DocxTable, DocxTables, suggest_docx
from app.pipeline.suggest.obsidian import NoteFile, suggest_obsidian
from app.pipeline.suggest.types import Finding, Limits, Proposal, SuggestResult, canonical

# The source types a folder can be suggested for (Azure DevOps comes later).
SUGGEST_SOURCES: tuple[str, ...] = ("docx", "obsidian")


class EmptyFolderError(Exception):
    """The folder holds no documents of the source type."""


def _visible(parts: tuple[str, ...]) -> bool:
    return not parts[-1].startswith(".")


def _across_folders(found: list[Path]) -> list[Path]:
    """The files a subfolder at a time in turn, so that a sample reaches
    folders that sort late (#183). The same files give the same order."""
    folders: dict[Path, list[Path]] = {}
    for path in found:
        folders.setdefault(path.parent, []).append(path)
    ranked = [
        (rank, folder.as_posix(), path) for folder, paths in folders.items() for rank, path in enumerate(paths)
    ]
    return [path for _, _, path in sorted(ranked, key=lambda entry: entry[:2])]


def suggest_config(
    source_type: str,
    source_path: str,
    limits: Limits = Limits(),
    clock: Callable[[], float] = time.monotonic,
) -> SuggestResult:
    if source_type not in SUGGEST_SOURCES:
        raise ValueError(f"no suggestions for source_type {source_type!r}; expected one of {list(SUGGEST_SOURCES)}")
    root = Path(source_path)
    started = clock()
    pattern, cap = ("*.md", limits.max_notes) if source_type == "obsidian" else ("*.docx", limits.max_docx)
    found = [
        f for f in find_files(source_path, pattern, _visible) if not f.name.startswith("~$")
    ]
    if not found:
        raise EmptyFolderError(source_path)

    if source_type == "docx":
        found = _across_folders(found)
    read: list[Path] = []
    for path in found[:cap]:
        if clock() - started > limits.seconds:
            break
        read.append(path)
    sampled = len(read) < len(found)

    def relative(path: Path) -> str:
        return path.relative_to(root).as_posix()

    proposal: Proposal
    if source_type == "obsidian":
        notes = [NoteFile(relative(p), p.read_text(encoding="utf-8", errors="replace")) for p in read]
        proposal = suggest_obsidian(notes)
    else:
        documents: list[DocxTables] = []
        unreadable: list[str] = []
        for path in read:
            try:
                blocks = body_blocks(DocxDocument(str(path)))
            except Exception:  # noqa: BLE001 - a broken file is reported, not fatal
                unreadable.append(relative(path))
                continue
            tables: list[DocxTable] = []
            body: list[Line | int] = []
            for block in blocks:
                if isinstance(block, Line):
                    body.append(block)
                else:
                    body.append(len(tables))
                    tables.append(DocxTable(tuple(block[1]), block[0]))
            documents.append(DocxTables(relative(path), tuple(tables), tuple(body)))
        proposal = suggest_docx(documents)
        if unreadable:
            proposal = Proposal(
                draft=proposal.draft,
                suggestions=proposal.suggestions,
                unmapped=proposal.unmapped
                + tuple(
                    Finding(subject=name, reason="not_included", evidence=f"`{name}` couldn't be read as a Word document")
                    for name in unreadable
                ),
            )
    return SuggestResult(
        source_type=source_type, proposal=proposal, sampled=sampled, scanned=len(read), found=len(found)
    )


def as_dict(result: SuggestResult) -> dict[str, Any]:
    """The result as the API returns it, every list in a fixed order."""
    proposal = result.proposal
    return {
        "source_type": result.source_type,
        "draft": proposal.draft,
        "suggestions": [
            {
                "id": s.id,
                "label": s.label,
                "evidence": s.evidence,
                "applied": s.applied,
                "path": list(s.path),
                "value": canonical(s.value),
                "sample_count": s.sample_count,
                "samples": [asdict(sample) for sample in s.samples],
                "prefixes": list(s.prefixes),
                "doubt": s.doubt,
                "likely": s.likely,
            }
            for s in sorted(proposal.suggestions, key=lambda s: s.id)
        ],
        "unmapped": [
            {"subject": f.subject, "reason": f.reason, "evidence": f.evidence}
            for f in sorted(proposal.unmapped, key=lambda f: (f.reason, f.subject, f.evidence))
        ],
        "sampled": result.sampled,
        "scanned": result.scanned,
        "found": result.found,
    }
