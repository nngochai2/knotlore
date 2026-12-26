"""Suggest an Obsidian config from a vault's notes (#153, ADR-0046).

Pure: it is given the notes' paths and text and reads nothing itself. It
reads them the way the adapter does (`sources/obsidian.py`: the NAA header,
frontmatter, wikilinks, keyword headings) and proposes:

- the tags folder (the folder whose notes other notes name on a `Tags:`
  line) and the main folder (of the rest, the one with the most notes with a
  `Status:`/`Tags:` header); those two are included, every other folder is
  reported as not included;
- a type for a subfolder only when its name is a type or a close synonym,
  reporting the rest as having no matching type (ADR-0002);
- relationship keywords for a phrase before links in at least
  `KEYWORD_MIN_NOTES` notes that is a relationship-type synonym, keeping the
  defaults; in fewer notes it is an unticked suggestion;
- a keyword for a heading that links sit under in at least
  `HEADING_MIN_SHARE` of the notes (keyword headings, #68).
"""

from __future__ import annotations

import copy
import importlib
import re
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Any

from app.configs.templates import config_template
from app.pipeline.sources.obsidian import (
    _WIKILINK_RE,
    frontmatter_tags,
    parse_header,
    split_frontmatter,
)
from app.pipeline.suggest.types import Finding, Proposal, Suggestion, canonical

_kg_schema = importlib.import_module("kg-schema")

# A phrase before links becomes a keyword when it is in this many notes.
KEYWORD_MIN_NOTES = 3
# A heading becomes a keyword when links sit under it in this share of notes.
HEADING_MIN_SHARE = 0.30

DRAFT_NAME = "Suggested rules"

# Folder names that say what a note is, besides the type names themselves.
_FOLDER_SYNONYMS: dict[str, str] = {
    "adr": "DECISION",
    "adrs": "DECISION",
    "decisions": "DECISION",
    "glossary": "BUSINESS_TERM",
    "glossaries": "BUSINESS_TERM",
    "conventions": "CONVENTION",
    "rules": "RULE",
    "flows": "FLOW",
    "tasks": "TASK",
}
# Not suggested for a folder: NOTE is what an unmapped note is anyway, and a
# TAG is a note in the tags folder.
_NOT_FOLDER_TYPES = frozenset({"NOTE", "TAG"})

# Phrases before a link, or headings above links, by relationship type.
_REL_SYNONYMS: dict[str, str] = {
    "depends on": "DEPENDS_ON",
    "requires": "DEPENDS_ON",
    "dependencies": "DEPENDS_ON",
    "extends": "EXTENDS",
    "builds on": "EXTENDS",
    "uses": "USES",
    "calls": "USES",
    "connects to": "CONNECTS_TO",
    "talks to": "CONNECTS_TO",
    "implements": "IMPLEMENTS",
    "related to": "RELATES_TO",
    "relates to": "RELATES_TO",
    "related": "RELATES_TO",
    "related notes": "RELATES_TO",
    "see also": "RELATES_TO",
    "fixes": "FIXES",
    "resolves": "RESOLVES",
    "caused by": "CAUSED_BY",
    "follows": "FOLLOWS",
    "violates": "VIOLATES",
    "references": "REFERENCES",
    "reference": "REFERENCES",
    "refers to": "REFERENCES",
    "sources": "REFERENCES",
}

_EXCLUDED_NAME_RE = re.compile(r"templat|attach|archiv", re.IGNORECASE)
_TAGS_LINE_RE = re.compile(r"^Tags:", re.IGNORECASE)
_HEADER_LINE_RE = re.compile(
    r"^(?:\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}|\d{2}-\d{2}-\d{4}\s+\d{2}:\d{2}|Status:|Tags:)", re.IGNORECASE
)
_HEADING_RE = re.compile(r"^ {0,3}(#{1,6})[ \t]+(.*?)[ \t#]*$")
_LIST_ITEM_RE = re.compile(r"^[ \t]*(?:[-*+]|\d+[.)])[ \t]+")
_FENCE_RE = re.compile(r"^[ \t]*(?:```|~~~)")
_ANY_LINK_RE = re.compile(r"!?\[\[[^\]]*\]\]")
_LEADING_NUMBER_RE = re.compile(r"^[\d\s._-]+")
_WORD_RE = re.compile(r"[a-z][a-z'-]*")


@dataclass(frozen=True)
class NoteFile:
    """A note: its path relative to the vault, with `/`, and its text."""

    path: str
    text: str


@dataclass(frozen=True)
class _Note:
    path: str
    parts: tuple[str, ...]
    top: str  # "" for a note at the vault root
    stem: str
    has_header: bool
    tag_targets: frozenset[str]
    status: str
    body: tuple[str, ...]


def _parse(note: NoteFile) -> _Note:
    parts = tuple(note.path.split("/"))
    frontmatter, lines = split_frontmatter(note.text.splitlines())
    _created, status, tag_links, _ = parse_header(lines)
    header_end = _header_end(lines)
    tags_line = any(_TAGS_LINE_RE.match(line) for line in lines[:header_end])
    header = bool(status) or tags_line or any(key in frontmatter for key in ("status", "tags", "tag"))
    targets = {link.target.lower() for link in tag_links} | {t.lower() for t in frontmatter_tags(frontmatter)}
    return _Note(
        path=note.path,
        parts=parts,
        top=parts[0] if len(parts) > 1 else "",
        stem=PurePosixPath(parts[-1]).stem,
        has_header=header,
        tag_targets=frozenset(targets),
        status=status,
        body=tuple(lines[header_end:]),
    )


def _header_end(lines: Sequence[str]) -> int:
    """Where the NAA header's lines end: a date, `Status:` and `Tags:` line,
    and the tag links under `Tags:`. `parse_header` counts every line after
    `Tags:` within the first 25 as header, which would hide a short note's
    headings and links from the suggestions."""
    end = 0
    in_tags = False
    for i, line in enumerate(lines[:25]):
        stripped = line.strip()
        if _HEADER_LINE_RE.match(stripped):
            in_tags = bool(_TAGS_LINE_RE.match(stripped))
            end = i + 1
        elif in_tags and stripped and (stripped.startswith("[[") or line[:1] in (" ", "\t")):
            end = i + 1
        elif not stripped:
            in_tags = False  # blank lines between header lines are fine
        else:
            break  # the first other line starts the body
    return end


def _plural(count: int, word: str) -> str:
    return f"{count} {word}" if count == 1 else f"{count} {word}s"


def _folder_type(name: str) -> str | None:
    """The type a folder's name says, or None. A leading number such as
    `1 - ` is ignored."""
    wanted = _LEADING_NUMBER_RE.sub("", name).strip().lower()
    if wanted in _FOLDER_SYNONYMS:
        return _FOLDER_SYNONYMS[wanted]
    for entity_type in _kg_schema.ENTITY_TYPES:
        if entity_type in _NOT_FOLDER_TYPES:
            continue
        spoken = entity_type.lower().replace("_", " ")
        if wanted in (spoken, f"{spoken}s"):
            return str(entity_type)
    return None


def _without_links(text: str) -> str:
    return _ANY_LINK_RE.sub("", text)


def _phrases_before_links(body: Sequence[str]) -> tuple[set[str], set[str]]:
    """The synonym phrases before links in a note's body, and the labels of
    `Label: [[link]]` lines that are no synonym."""
    matched: set[str] = set()
    labels: set[str] = set()
    in_fence = False
    for line in body:
        if _FENCE_RE.match(line):
            in_fence = not in_fence
            continue
        if in_fence or _HEADING_RE.match(line):
            continue
        for link in _WIKILINK_RE.finditer(line):
            before = _LIST_ITEM_RE.sub("", _without_links(line[: link.start()])).rstrip(" \t,;")
            if before.endswith(":"):
                label = before[:-1].strip()
                label = re.split(r"[.!?]\s", label)[-1].strip().lower()
                if not label or len(label.split()) > 3:
                    continue
                if label in _REL_SYNONYMS:
                    matched.add(label)
                else:
                    labels.add(label)
                continue
            words = _WORD_RE.findall(before.lower())
            for size in (3, 2, 1):
                phrase = " ".join(words[-size:]) if len(words) >= size else ""
                if phrase in _REL_SYNONYMS:
                    matched.add(phrase)
                    break
    return matched, labels


def _headings_over_links(body: Sequence[str]) -> dict[str, str]:
    """The headings that list items or link-only lines with links sit under,
    by their lowercase text, with the heading as written."""
    found: dict[str, str] = {}
    heading: tuple[str, str] | None = None
    in_fence = False
    for line in body:
        if _FENCE_RE.match(line):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        if match := _HEADING_RE.match(line):
            text = _without_links(match.group(2)).strip().rstrip(":").strip()
            heading = (text.lower(), f"{match.group(1)} {text}") if text else None
            continue
        if heading is None or not _WIKILINK_RE.search(line):
            continue
        link_only = not _without_links(line).strip(" \t,;&/")
        if _LIST_ITEM_RE.match(line) or link_only:
            found.setdefault(*heading)
    return found


def _keyword_covers(keywords: dict[str, str], text: str, rel_type: str) -> bool:
    """Whether a keyword already types `text` as `rel_type` (the adapter
    matches keywords anywhere in a heading)."""
    return any(keyword in text and found == rel_type for keyword, found in keywords.items())


def apply_suggestion(draft: dict[str, Any], suggestion: Suggestion) -> None:
    """Put a suggestion's value at its path in `draft`."""
    target: Any = draft
    for key in suggestion.path[:-1]:
        target = target.setdefault(key, {})
    last = suggestion.path[-1]
    if isinstance(target.get(last), list) and not isinstance(suggestion.value, list):
        if suggestion.value not in target[last]:
            target[last].append(suggestion.value)
    else:
        target[last] = copy.deepcopy(suggestion.value)


def suggest_obsidian(files: Sequence[NoteFile]) -> Proposal:
    notes = [_parse(f) for f in sorted(files, key=lambda f: f.path)]
    template = config_template("obsidian")
    assert template is not None
    draft: dict[str, Any] = {**template, "name": DRAFT_NAME}
    suggestions: list[Suggestion] = []
    unmapped: list[Finding] = []

    by_folder: dict[str, list[_Note]] = defaultdict(list)
    for note in notes:
        by_folder[note.top].append(note)
    folders = sorted(name for name in by_folder if name)

    # The tags folder: its notes are what `Tags:` lines name.
    targets = set().union(*(note.tag_targets for note in notes)) if notes else set()
    named = {f: sum(1 for n in by_folder[f] if n.stem.lower() in targets) for f in folders}
    tags_folder = _most(folders, named)
    if tags_folder is not None and named[tags_folder] == 0:
        tags_folder = None
    if tags_folder is not None:
        suggestions.append(
            Suggestion(
                id="tags_folder",
                label=f"Tags folder: {tags_folder}",
                evidence=f"folder `{tags_folder}/`: {_plural(named[tags_folder], 'note')} named on `Tags:` lines or in `tags` properties",
                applied=True,
                path=("tags_folder",),
                value=tags_folder,
            )
        )
    else:
        unmapped.append(
            Finding(
                subject="Tags folder",
                reason="not_found",
                evidence=f"no folder's notes are named on a `Tags:` line or in a `tags` property; the default `{draft['tags_folder']}` is kept",
            )
        )

    # The main folder: of the rest, the most notes with a header.
    rest = [f for f in folders if f != tags_folder]
    headered = {f: sum(1 for n in by_folder[f] if n.has_header) for f in rest}
    main_folder = _most(rest, headered)
    if main_folder is not None and headered[main_folder] == 0:
        # No headers anywhere: the folder with the most notes.
        main_folder = _most(rest, {f: len(by_folder[f]) for f in rest})
    if main_folder is not None:
        count = headered[main_folder]
        basis = (
            f"{count} of {_plural(len(by_folder[main_folder]), 'note')} with a `Status:`/`Tags:` header or properties"
            if count
            else f"{_plural(len(by_folder[main_folder]), 'note')}, the most of any folder; none has a `Status:`/`Tags:` header"
        )
        suggestions.append(
            Suggestion(
                id="main_folder",
                label=f"Main folder: {main_folder}",
                evidence=f"folder `{main_folder}/`: {basis}",
                applied=True,
                path=("main_folder",),
                value=main_folder,
            )
        )
    else:
        unmapped.append(
            Finding(
                subject="Main folder",
                reason="not_found",
                evidence=f"no folder holds notes; the default `{draft['main_folder']}` is kept",
            )
        )

    included = sorted(f for f in (main_folder, tags_folder) if f is not None)
    if included:
        suggestions.append(
            Suggestion(
                id="include_folders",
                label=f"Folders to include: {', '.join(included)}",
                evidence="the main folder and the tags folder",
                applied=True,
                path=("include_folders",),
                value=included,
            )
        )

    for folder in rest:
        if folder == main_folder:
            continue
        count = len(by_folder[folder])
        if _EXCLUDED_NAME_RE.search(folder):
            why = "named like templates, attachments or an archive"
        elif headered[folder] == 0:
            why = "none with a `Status:`/`Tags:` header"
        else:
            why = f"{headered[folder]} with a header; only the main and tags folders are included"
        unmapped.append(
            Finding(subject=f"{folder}/", reason="not_included", evidence=f"`{folder}/`: {_plural(count, 'note')}, {why}")
        )
    if by_folder.get(""):
        unmapped.append(
            Finding(
                subject="Vault root",
                reason="not_included",
                evidence=f"{_plural(len(by_folder['']), 'note')} at the vault root, outside any folder",
            )
        )

    main_notes = by_folder.get(main_folder, []) if main_folder is not None else []

    # Subfolder -> type, by the folder each note sits in (the adapter's subfolder).
    subfolders: dict[str, list[_Note]] = defaultdict(list)
    shown: dict[str, str] = {}
    for note in main_notes:
        if len(note.parts) > 2:
            name = note.parts[-2]
            subfolders[name.lower()].append(note)
            shown.setdefault(name.lower(), name)
    for key in sorted(subfolders):
        name, count = shown[key], len(subfolders[key])
        entity_type = _folder_type(name)
        if entity_type is None:
            unmapped.append(
                Finding(
                    subject=f"{name}/",
                    reason="no_matching_type",
                    evidence=f"`{name}/`: {_plural(count, 'note')}, no matching type",
                )
            )
            continue
        suggestions.append(
            Suggestion(
                id=f"folder:{key}",
                label=f"{name}/ → {entity_type}",
                evidence=f"folder `{name}/`: {_plural(count, 'note')} → {entity_type}",
                applied=True,
                path=("subfolder_type_map", key),
                value=entity_type,
            )
        )

    # Relationship keywords: phrases before links.
    keywords: dict[str, str] = dict(draft["rel_keywords"])
    phrase_notes: dict[str, set[str]] = defaultdict(set)
    label_notes: dict[str, set[str]] = defaultdict(set)
    headings: dict[str, set[str]] = defaultdict(set)
    heading_shown: dict[str, str] = {}
    for note in main_notes:
        matched, labels = _phrases_before_links(note.body)
        for phrase in matched:
            phrase_notes[phrase].add(note.path)
        for label in labels:
            label_notes[label].add(note.path)
        for key, written in _headings_over_links(note.body).items():
            headings[key].add(note.path)
            heading_shown.setdefault(key, written)

    for phrase in sorted(phrase_notes):
        rel_type = _REL_SYNONYMS[phrase]
        if keywords.get(phrase) == rel_type:
            continue  # a default already
        count = len(phrase_notes[phrase])
        confident = count >= KEYWORD_MIN_NOTES
        suggestions.append(
            Suggestion(
                id=f"keyword:{phrase}",
                label=f"“{phrase}” → {rel_type}",
                evidence=f"phrase `{phrase}` before links in {_plural(count, 'note')} → {rel_type}",
                applied=confident,
                path=("rel_keywords", phrase),
                value=rel_type,
            )
        )
    for label in sorted(label_notes):
        count = len(label_notes[label])
        if count >= KEYWORD_MIN_NOTES:
            unmapped.append(
                Finding(
                    subject=f"{label}:",
                    reason="no_matching_type",
                    evidence=f"phrase `{label}:` before links in {_plural(count, 'note')}, no matching type",
                )
            )

    # Headings over links (#68).
    total = len(main_notes)
    for key in sorted(headings):
        count = len(headings[key])
        share = count / total if total else 0.0
        written = heading_shown[key]
        heading_type = _REL_SYNONYMS.get(key)
        basis = f"heading `{written}`: links under it in {count} of {_plural(total, 'note')} ({round(share * 100)}%)"
        if heading_type is None:
            if share >= HEADING_MIN_SHARE:
                unmapped.append(Finding(subject=written, reason="no_matching_type", evidence=f"{basis}, no matching type"))
            continue
        if _keyword_covers(keywords, key, heading_type):
            continue
        suggestions.append(
            Suggestion(
                id=f"heading:{key}",
                label=f"{written} → {heading_type}",
                evidence=f"{basis} → {heading_type}",
                applied=share >= HEADING_MIN_SHARE,
                path=("rel_keywords", key),
                value=heading_type,
            )
        )

    # Status markers stay status: the adapter reads them (#12 of the decision).
    statuses = sorted({n.status for n in main_notes if n.status})
    if statuses:
        markers = ", ".join(f"`#{s}`" for s in statuses)
        with_status = sum(1 for n in main_notes if n.status)
        unmapped.append(
            Finding(
                subject="Status: markers",
                reason="left_as_status",
                evidence=f"{markers} on `Status:` lines in {_plural(with_status, 'note')}: read as status, not tags",
            )
        )

    for suggestion in suggestions:
        if suggestion.applied:
            apply_suggestion(draft, suggestion)
    return Proposal(draft=canonical(draft), suggestions=tuple(suggestions), unmapped=tuple(unmapped))


def _most(names: list[str], counts: dict[str, int]) -> str | None:
    """The name with the highest count; on a tie, the one that sorts first."""
    return min(names, key=lambda name: (-counts[name], name), default=None)
