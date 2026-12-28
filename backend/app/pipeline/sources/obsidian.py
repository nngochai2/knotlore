"""Obsidian source adapter (spec §4.1, §7; ADR-0001, ADR-0004).

Parsing logic (header format, wikilink regex, classification) is lifted
from NAA/pipeline/src/parser.py and NAA/pipeline/src/config.py, which are
hand-rolled regex over raw `.md` text — deterministic, not LLM-based
(ADR-0001). The one behavioral change from NAA: vault-specific
classification config (folder->type map, keyword signals,
relationship-inference keywords, included folders) is read from per-config
YAML instead of hardcoded Python constants (ADR-0004).
"""

from __future__ import annotations

import hashlib
import math
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

import yaml

from app.pipeline.sources.files import find_files
from app.pipeline.sources.ids import document_id
from app.pipeline.sources.obsidian_schema import RESERVED_PROPERTY_NAMES
from app.pipeline.types import (
    Entity,
    ExplicitEdge,
    ExtractionResult,
    LoadedDoc,
    Relationship,
    SourceDoc,
)

_DATE_LINE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})\s+(\d{2}:\d{2})")  # YYYY-MM-DD
_DATE_LINE_RE_EU = re.compile(r"^(\d{2})-(\d{2})-(\d{4})\s+(\d{2}:\d{2})")  # DD-MM-YYYY
_STATUS_RE = re.compile(r"^Status:\s*#(\w+)", re.IGNORECASE)
_TAGS_START_RE = re.compile(r"^Tags:\s*(.*)", re.IGNORECASE)
# (?<!!) excludes Obsidian image embeds: ![[image.png]]
# Group 1 is greedy ([^\]|#]+) so the full target name is always captured
_WIKILINK_RE = re.compile(r"(?<!!)\[\[([^\]|#]+)(?:#[^\]|]*)?\|?([^\]]*?)\]\]")

# Markdown structure, for the keywords a link inherits (#68).
_HEADING_RE = re.compile(r"^ {0,3}(#{1,6})(?:[ \t]+(.*))?$")
_LIST_ITEM_RE = re.compile(r"^([ \t]*)(?:[-*+]|\d+[.)])(?:[ \t]+(.*))?$")
_FENCE_RE = re.compile(r"^[ \t]*(?:```|~~~)")
_THEMATIC_BREAK_RE = re.compile(r"^[ \t]*([-*_])(?:[ \t]*\1){2,}[ \t]*$")
_LINK_OR_EMBED_RE = re.compile(r"!?\[\[[^\]]*\]\]")
_TAB_COLUMNS = 4
_HEADER_SCAN_LINES = 25


@dataclass(frozen=True)
class FrontmatterConfig:
    """What to read from a note's YAML frontmatter (#60, ADR-0043). The block
    itself is always stripped from the body; this only says which keys to use."""

    type_key: str = "type"
    # Lowercased frontmatter value -> kg-schema entity type.
    type_map: dict[str, str] = field(default_factory=dict)
    # Frontmatter keys copied onto the entity's properties.
    property_keys: tuple[str, ...] = ()


@dataclass(frozen=True)
class ObsidianSourceConfig:
    """Per-vault classification config (ADR-0004) — moved out of NAA's
    hardcoded Python into YAML, loaded via `load_config()`."""

    include_folders: tuple[str, ...]
    tags_folder: str
    main_folder: str
    subfolder_type_map: dict[str, str]
    type_signals: dict[str, tuple[str, ...]]
    rel_keywords: dict[str, str]
    frontmatter: FrontmatterConfig | None = None


@dataclass(frozen=True)
class _NoteMetadata:
    """The fields `load()` discovers and `extract()` classifies with —
    always travel together, so they get one typed home in
    `LoadedDoc.metadata["note"]` instead of five loose string keys."""

    title: str
    is_tag_note: bool
    subfolder: str = ""
    status: str = ""
    header_created_at: str = ""
    frontmatter: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class _WikiLink:
    target: str
    alias: str
    context: str
    relationship: str
    is_tag_link: bool = False


def infer_relationship(context: str, rel_keywords: dict[str, str]) -> str:
    """Relationship type for a link, from the text that precedes it.

    The keyword nearest the end of `context` (i.e. nearest the link) wins, so
    `Related to [[A]], depends on [[B]]` types B as DEPENDS_ON. Keywords that
    end at the same position (one a suffix of the other) tie-break by
    `rel_keywords` order. No keyword -> LINKS_TO.
    """
    return _keyword_type(context, rel_keywords) or "LINKS_TO"


def _keyword_type(context: str, rel_keywords: dict[str, str]) -> str | None:
    """The type of the keyword ending nearest the end of `context`, if any."""
    context = context.lower()
    best_end = -1
    best_type = None
    for keyword, rel_type in rel_keywords.items():
        pos = context.rfind(keyword)
        if pos < 0:
            continue
        end = pos + len(keyword)
        if end > best_end:
            best_end = end
            best_type = rel_type
    return best_type


def _indent_columns(line: str) -> int:
    indent = line[: len(line) - len(line.lstrip(" \t"))]
    return len(indent) + indent.count("\t") * (_TAB_COLUMNS - 1)


def _is_link_only(line: str) -> bool:
    return "[[" in line and not _LINK_OR_EMBED_RE.sub("", line).strip(" \t,;&/")


def _inherited_types(lines: list[str], rel_keywords: dict[str, str]) -> list[str | None]:
    """For each line, the type its links take from the structure above it
    when their own line names none: the nearest keyword parent bullet, else
    the nearest keyword heading (#68, ADR-0007 amendment).

    A heading reaches the list items and link-only lines beneath it, up to a
    heading of its level or higher, or the first prose paragraph. A bullet
    reaches everything indented further than it."""
    headings: list[tuple[int, str | None]] = []  # (level, its own type)
    bullets: list[tuple[int, str | None]] = []  # (indent columns, its own type)
    in_fence = False
    inherited: list[str | None] = []

    def own_type(text: str | None) -> str | None:
        # Without the links: a note's title is not a keyword.
        return _keyword_type(_WIKILINK_RE.sub("", text or ""), rel_keywords)

    def nearest(stack: list[tuple[int, str | None]]) -> str | None:
        return next((found for _, found in reversed(stack) if found), None)

    def end_at_prose() -> None:
        bullets.clear()
        headings[:] = [(level, None) for level, _ in headings]

    for raw_line in lines:
        line = raw_line.rstrip("\r")
        inherits: str | None = None
        if _FENCE_RE.match(line):
            in_fence = not in_fence
            end_at_prose()
        elif in_fence or not line.strip():
            pass
        elif heading := _HEADING_RE.match(line):
            level = len(heading.group(1))
            bullets.clear()
            while headings and headings[-1][0] >= level:
                headings.pop()
            headings.append((level, own_type(heading.group(2))))
        elif _THEMATIC_BREAK_RE.match(line):
            bullets.clear()
        else:
            indent = _indent_columns(line)
            while bullets and bullets[-1][0] >= indent:
                bullets.pop()
            if item := _LIST_ITEM_RE.match(line):
                inherits = nearest(bullets) or nearest(headings)
                bullets.append((indent, own_type(item.group(2))))
            elif bullets or _is_link_only(line):
                # Indented under a list item, it is part of that item.
                inherits = nearest(bullets) or nearest(headings)
            else:
                end_at_prose()
        inherited.append(inherits)
    return inherited


def extract_wikilinks_from_text(
    text: str, rel_keywords: dict[str, str], is_tag_section: bool = False
) -> list[_WikiLink]:
    links = []
    inherited = _inherited_types(text.split("\n"), rel_keywords)
    for m in _WIKILINK_RE.finditer(text):
        target = m.group(1).strip()
        alias = m.group(2).strip() or target
        start = max(0, m.start() - 60)
        end = min(len(text), m.end() + 60)
        ctx = text[start:end].replace("\n", " ")
        # Keyword scope is the link's own line, before the link (#62): the
        # +-60 char `ctx` window above is provenance text only, and crossing
        # lines let neighbouring "Related to:" / "Depends on:" lines leak.
        line_start = text.rfind("\n", 0, m.start()) + 1
        before_link = text[line_start : m.start()]
        if is_tag_section:
            rel = "TAGGED_WITH"
        else:
            rel = (
                _keyword_type(before_link, rel_keywords)
                or inherited[text.count("\n", 0, m.start())]
                or "LINKS_TO"
            )
        links.append(
            _WikiLink(target=target, alias=alias, context=ctx, relationship=rel, is_tag_link=is_tag_section)
        )
    return links


def split_frontmatter(lines: list[str]) -> tuple[dict[str, Any], list[str]]:
    """Split a leading `---` YAML block off a note (#60, ADR-0043).

    Returns (frontmatter, remaining_lines). The block counts only when the
    first line is exactly `---` and a closing `---` or `...` follows. A block
    that does not parse to a mapping is still stripped, as Obsidian treats it
    as properties, but yields no data. A note without a block comes back
    untouched, so NAA-format notes are unaffected.
    """
    if not lines or lines[0].lstrip("﻿").rstrip() != "---":
        return {}, lines
    for i in range(1, len(lines)):
        if lines[i].rstrip() in ("---", "..."):
            try:
                data = yaml.safe_load("\n".join(lines[1:i]))
            except (yaml.YAMLError, ValueError, OverflowError):
                # ValueError: a timestamp like 2026-02-30 is valid YAML that
                # `datetime` refuses; the document must still load.
                data = None
            return (data if isinstance(data, dict) else {}), lines[i + 1 :]
    return {}, lines


def _coerce_scalar(value: Any) -> Any:
    """A YAML scalar as something Neo4j can store, or None for anything else."""
    if isinstance(value, float):
        return value if math.isfinite(value) else None  # `.nan`/`.inf` aren't valid JSON
    if isinstance(value, bool | int):
        return value
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, str):
        return value if value.strip() else None
    return None


def coerce_property(value: Any) -> Any:
    """A frontmatter value as a Neo4j property value, or None to skip it.

    Neo4j holds scalars and homogeneous lists: dates become ISO strings, a
    mixed list is stringified, and empty values and nested maps are dropped.
    """
    if isinstance(value, list | tuple):
        items = [v for v in value if v is not None]
        coerced = [_coerce_scalar(v) for v in items]
        if not coerced or any(v is None for v in coerced):
            return None
        if len({type(v) for v in coerced}) > 1:
            return [str(v) for v in coerced]
        return coerced
    return _coerce_scalar(value)


def resolve_status(frontmatter: Mapping[str, Any], header_status: str) -> str:
    """Frontmatter `status` when it is a usable scalar, else the NAA header's.

    Booleans don't count: YAML reads `status: no` as False, and "False" is
    not a status."""
    coerced = coerce_property(frontmatter.get("status")) if frontmatter else None
    if coerced is None or isinstance(coerced, list | bool):
        return header_status
    return str(coerced)


def _frontmatter_type(frontmatter: Mapping[str, Any] | None, fm: FrontmatterConfig) -> str:
    if not frontmatter:
        return ""
    raw = frontmatter.get(fm.type_key)
    if not isinstance(raw, str):
        return ""
    wanted = raw.strip().lower()
    return next((t for key, t in fm.type_map.items() if key.strip().lower() == wanted), "")


def frontmatter_properties(frontmatter: Mapping[str, Any], fm: FrontmatterConfig | None) -> dict[str, Any]:
    """The configured frontmatter keys, coerced, minus reserved property names
    (the sink merges entity properties over the node, so a key like `origin`
    must never be copied)."""
    if fm is None:
        return {}
    props: dict[str, Any] = {}
    for key in fm.property_keys:
        if key in RESERVED_PROPERTY_NAMES or key not in frontmatter:
            continue
        value = coerce_property(frontmatter[key])
        if value is not None:
            props[key] = value
    return props


def _property_strings(value: Any) -> list[str]:
    """The strings in a property value: itself, or those in its list."""
    return [v for v in (value if isinstance(value, list) else [value]) if isinstance(v, str)]


def frontmatter_tags(frontmatter: Mapping[str, Any]) -> list[str]:
    """The `tags` (or `tag`) property as names: a list, or a string split on
    commas and spaces, without any leading `#`. Wikilinks in it are left to
    `frontmatter_links`."""
    names = []
    for key in ("tags", "tag"):
        for value in _property_strings(frontmatter.get(key)):
            for name in re.split(r"[,\s]+", _WIKILINK_RE.sub("", value)):
                if name.lstrip("#"):
                    names.append(name.lstrip("#"))
    return names


def frontmatter_links(
    frontmatter: Mapping[str, Any], config: ObsidianSourceConfig
) -> list[_WikiLink]:
    """The wikilinks in property values (#71), typed by the property's name
    through `rel_keywords`. The type key and `status` are not read: their
    values say what the note is, not what it links to."""
    skipped = {"status"}
    if config.frontmatter is not None:
        skipped.add(config.frontmatter.type_key)

    links = []
    for key, value in frontmatter.items():
        if key in skipped:
            continue
        rel = infer_relationship(re.sub(r"[_-]", " ", str(key)), config.rel_keywords)
        for text in _property_strings(value):
            for m in _WIKILINK_RE.finditer(text):
                target = m.group(1).strip()
                links.append(
                    _WikiLink(
                        target=target,
                        alias=m.group(2).strip() or target,
                        context=f"frontmatter:{key}",
                        relationship=rel,
                    )
                )
    return links


def parse_header(lines: list[str]) -> tuple[str, str, list[_WikiLink], int]:
    """Parse custom Obsidian header (non-YAML).

    Returns (created_at, status, tag_links, body_start_line_index).

    Header lines are a date, `Status:`, `Tags:` and the tag links under it:
    lines starting `[[` or indented. The first other line closes that block,
    and once there has been a `Tags:` line, the first other line with text
    starts the body for good (#157, ADR-0007 amendment).
    """
    created_at = ""
    status = ""
    tag_links: list[_WikiLink] = []
    in_tags_block = False
    seen_tags = False
    last_i = -1  # index of the last recognised header line; -1 = none found
    for i, line in enumerate(lines[:_HEADER_SCAN_LINES]):
        stripped = line.strip()
        if not created_at:
            m = _DATE_LINE_RE.match(stripped)
            if m:
                created_at = f"{m.group(1)}T{m.group(2)}"
                last_i = i
                continue
            m = _DATE_LINE_RE_EU.match(stripped)
            if m:
                # Normalise DD-MM-YYYY -> YYYY-MM-DD
                created_at = f"{m.group(3)}-{m.group(2)}-{m.group(1)}T{m.group(4)}"
                last_i = i
                continue
        if not status:
            m = _STATUS_RE.match(stripped)
            if m:
                status = m.group(1)
                in_tags_block = False
                last_i = i
                continue
        m = _TAGS_START_RE.match(line)
        if m:
            in_tags_block = seen_tags = True
            last_i = i
            inline = m.group(1).strip()
            if inline:
                tag_links.extend(extract_wikilinks_from_text(inline, {}, is_tag_section=True))
            continue
        if in_tags_block:
            if stripped.startswith("[[") or (line.startswith((" ", "\t")) and stripped):
                tag_links.extend(extract_wikilinks_from_text(stripped, {}, is_tag_section=True))
                last_i = i
                continue
            in_tags_block = False
        if seen_tags and stripped:
            break
    return created_at, status, tag_links, last_i + 1


def _content_hashes(raw: str) -> tuple[str, str]:
    """(what a re-ingest compares to decide whether to skip a note, what an
    earlier release recorded for the same text where that differs, else "").

    Before #157 a `Tags:` line made every scanned line header. Those notes'
    text is unchanged, so their hash is salted to have them read again."""
    _frontmatter, lines = split_frontmatter(raw.splitlines())
    scanned = lines[:_HEADER_SCAN_LINES]
    _created, _status, _tag_links, body_start = parse_header(lines)
    plain = hashlib.md5(raw.encode()).hexdigest()
    if any(map(_TAGS_START_RE.match, scanned)) and body_start < len(scanned):
        return hashlib.md5(f"{raw}\0header-157".encode()).hexdigest(), plain
    return plain, ""


def classify_note(
    title: str,
    subfolder: str,
    body: str,
    config: ObsidianSourceConfig,
    frontmatter: Mapping[str, Any] | None = None,
) -> tuple[str, str]:
    """Classify a note into an entity type, per spec §5's enum.

    Precedence (ADR-0043): a mapped frontmatter type, then the subfolder map,
    then keyword scoring, then `NOTE`. Returns (entity_type, rule_id) —
    rule_id names whichever classification path fired, since every
    `origin: extracted` node must carry one (§5).
    """
    if config.frontmatter is not None:
        fm_type = _frontmatter_type(frontmatter, config.frontmatter)
        if fm_type:
            return fm_type, f"frontmatter:{config.frontmatter.type_key}"

    note_type = config.subfolder_type_map.get(subfolder.lower(), "")
    if note_type:
        return note_type, f"subfolder:{subfolder.lower()}"

    combined = (title + " " + body[:400]).lower()
    scores: dict[str, int] = {t: 0 for t in config.type_signals}
    for ntype, keywords in config.type_signals.items():
        for kw in keywords:
            if kw in combined:
                scores[ntype] += 1
    best = max(scores, key=scores.__getitem__) if scores else ""
    if best and scores[best] > 0:
        return best, f"keyword-signal:{best}"

    return "NOTE", "default"


def default_include_subfolder(config: ObsidianSourceConfig) -> str:
    """Which folder a new note should live under to satisfy `discover()`'s
    inclusion filter (ADR-0004) when no vault-relative folder is already
    known for it -- e.g. a one-off preview upload with no vault position
    of its own (`app/api/preview.py`, ticket #9)."""
    return config.include_folders[0] if config.include_folders else config.main_folder


def obsidian_config_from_dict(raw: dict[str, Any]) -> ObsidianSourceConfig:
    """Build an `ObsidianSourceConfig` from an already-loaded dict -- the
    dict-input counterpart to `load_config`'s path-input, so a preview run
    built from `ConfigsStore` data (`app/api/preview.py`, ticket #9) and a
    job/CLI run built from a path on disk construct an identical config.
    Doesn't validate, matching `load_config`'s pre-existing behavior (see
    `sources/obsidian_schema.py`'s docstring: only the Configs API's write
    path validates)."""
    fm_raw = raw.get("frontmatter")
    frontmatter = (
        FrontmatterConfig(
            type_key=fm_raw.get("type_key", "type"),
            type_map=dict(fm_raw.get("type_map", {})),
            property_keys=tuple(fm_raw.get("property_keys", ())),
        )
        if fm_raw
        else None
    )
    return ObsidianSourceConfig(
        include_folders=tuple(raw["include_folders"]),
        tags_folder=raw["tags_folder"],
        main_folder=raw["main_folder"],
        subfolder_type_map=dict(raw["subfolder_type_map"]),
        type_signals={k: tuple(v) for k, v in raw["type_signals"].items()},
        rel_keywords=dict(raw["rel_keywords"]),
        frontmatter=frontmatter,
    )


def load_config(path: str) -> ObsidianSourceConfig:
    """Load a per-vault classification config from YAML (ADR-0004)."""
    with open(path, encoding="utf-8") as f:
        raw = yaml.safe_load(f)

    return obsidian_config_from_dict(raw)


class ObsidianSourceAdapter:
    """Lifted from NAA/pipeline/src/parser.py's `scan_vault`/`parse_note`
    (ADR-0001), split across `discover`/`load`/`extract` per the
    `SourceAdapter` protocol.

    Wikilink-target resolution needs to know every note's title up front
    (a note can link to one discovered later in vault-walk order, or to
    nothing at all — a dangling link, which NAA silently drops rather than
    writing a phantom node). `discover()` builds that title -> doc_id map
    once and caches it on the instance for `load()` to consult.
    """

    source_type = "obsidian"
    # Raise when the same file and config give different output (#172).
    parser_version = 1
    # A wikilink or tag only becomes an edge if its target note is there (#109).
    links_resolve_against_other_documents = True
    # Part of every id (ADR-0044); the pipeline sets an Instance's own.
    source_key = ""

    def __init__(self, config: ObsidianSourceConfig):
        self.config = config
        self._vault_root = Path()
        self._title_to_id: dict[str, str] = {}
        # Notes in the tags folder only: what a frontmatter tag may resolve to.
        self._tag_to_id: dict[str, str] = {}

    def discover(self, source_path: str) -> list[SourceDoc]:
        vault_root = Path(source_path)
        self._vault_root = vault_root
        include_parts = [tuple(folder.split("/")) for folder in self.config.include_folders]

        def may_hold_notes(parts: tuple[str, ...]) -> bool:
            """Hidden folders and those outside `include_folders` hold no
            notes, so they aren't opened and needn't be readable."""
            if parts[-1].startswith("."):
                return False
            return parts[0] == self.config.tags_folder or any(
                parts[: len(fp)] == fp[: len(parts)] for fp in include_parts
            )

        docs: list[SourceDoc] = []
        title_to_id: dict[str, str] = {}
        tag_to_id: dict[str, str] = {}
        for f in find_files(source_path, "*.md", may_hold_notes):
            rel_parts = f.relative_to(vault_root).parts
            top_folder = rel_parts[0] if rel_parts else ""
            included = top_folder == self.config.tags_folder or any(
                rel_parts[: len(fp)] == fp for fp in include_parts
            )
            if any(p.startswith(".") for p in rel_parts) or not included:
                continue

            relative_path = f.relative_to(vault_root)
            # .as_posix() (not str()) so doc_id is stable across OSes -- a
            # vault ingested on Windows and later re-ingested from the same
            # path on Linux (or vice versa) must hash identically, or the
            # skip/re-ingest logic (spec §6) would treat every doc as new.
            doc_id = document_id(self.source_key, relative_path.as_posix())
            former_hash = ""
            if top_folder == self.config.tags_folder:
                content_hash = hashlib.md5(f.stem.encode()).hexdigest()
            else:
                raw = f.read_text(encoding="utf-8", errors="replace")
                content_hash, former_hash = _content_hashes(raw)

            docs.append(
                SourceDoc(
                    doc_id=doc_id,
                    path=str(f),
                    content_hash=content_hash,
                    label=relative_path.as_posix(),
                    former_hash=former_hash,
                )
            )
            title_to_id[f.stem.lower()] = doc_id
            if top_folder == self.config.tags_folder:
                tag_to_id[f.stem.lower()] = doc_id

        self._title_to_id = title_to_id
        self._tag_to_id = tag_to_id
        return docs

    def _folder_hint(self, path: Path) -> str:
        try:
            rel = path.relative_to(self._vault_root / self.config.main_folder)
            return rel.parts[-2] if len(rel.parts) > 1 else ""
        except ValueError:
            return ""

    def load(self, doc: SourceDoc) -> LoadedDoc:
        path = Path(doc.path)
        title = path.stem
        rel_parts = path.relative_to(self._vault_root).parts
        top_folder = rel_parts[0] if rel_parts else ""

        if top_folder == self.config.tags_folder:
            note_metadata: _NoteMetadata = _NoteMetadata(title=title, is_tag_note=True)
            return LoadedDoc(doc=doc, content="", metadata={"note": note_metadata})

        raw = path.read_text(encoding="utf-8", errors="replace")
        frontmatter, lines = split_frontmatter(raw.splitlines())
        header_created_at, header_status, tag_links, header_end = parse_header(lines)
        status = resolve_status(frontmatter, header_status)
        body = "\n".join(lines[header_end:])
        body_links = extract_wikilinks_from_text(body, self.config.rel_keywords, is_tag_section=False)

        tags = [
            _WikiLink(
                target=tag,
                alias=tag,
                context="frontmatter:tags",
                relationship="TAGGED_WITH",
                is_tag_link=True,
            )
            for tag in frontmatter_tags(frontmatter)
        ]
        resolvable = [(link, self._tag_to_id) for link in tags] + [
            (link, self._title_to_id)
            for link in tag_links + body_links + frontmatter_links(frontmatter, self.config)
        ]

        explicit_edges = []
        for link, targets in resolvable:
            to_id = targets.get(link.target.lower())
            if to_id is None:
                continue  # dangling wikilink target: drop it, matching NAA exactly
            explicit_edges.append(
                ExplicitEdge(
                    from_id=doc.doc_id,
                    to_id=to_id,
                    type=link.relationship,
                    properties={"alias": link.alias, "context": link.context},
                )
            )

        return LoadedDoc(
            doc=doc,
            content=body,
            explicit_edges=tuple(explicit_edges),
            metadata={
                "note": _NoteMetadata(
                    title=title,
                    is_tag_note=False,
                    subfolder=self._folder_hint(path),
                    status=status,
                    header_created_at=header_created_at,
                    frontmatter=frontmatter,
                )
            },
        )

    def extract(self, loaded: LoadedDoc, config: Any) -> ExtractionResult:
        # `config` is unused here: this adapter already has its config bound
        # at construction (discover()/load() need it too, and neither takes
        # a config parameter per the SourceAdapter protocol). Kept on the
        # signature for uniformity with sources whose rule engine genuinely
        # needs a per-call config (docx).
        note = loaded.metadata["note"]
        assert isinstance(note, _NoteMetadata)

        if note.is_tag_note:
            entity = Entity(
                id=loaded.doc.doc_id,
                type="TAG",
                name=note.title,
                origin="extracted",
                rule_id="tag-folder",
            )
        else:
            note_type, rule_id = classify_note(
                note.title, note.subfolder, loaded.content, self.config, note.frontmatter
            )
            entity = Entity(
                id=loaded.doc.doc_id,
                type=note_type,
                name=note.title,
                origin="extracted",
                rule_id=rule_id,
                properties={
                    "subfolder": note.subfolder,
                    "status": note.status,
                    "header_created_at": note.header_created_at,
                    **frontmatter_properties(note.frontmatter, self.config.frontmatter),
                },
            )

        relationships = tuple(
            Relationship(
                from_id=edge.from_id,
                to_id=edge.to_id,
                type=edge.type,
                origin="explicit",
                properties=edge.properties,
            )
            for edge in loaded.explicit_edges
        )

        return ExtractionResult(
            doc_id=loaded.doc.doc_id,
            content_hash=loaded.doc.content_hash,
            entities=(entity,),
            relationships=relationships,
        )
