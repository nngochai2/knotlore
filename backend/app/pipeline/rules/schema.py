"""JSON Schema for docx parsing-rule files (spec §7; ADR-0001, ADR-0005).

The rule-file shape is lifted from NAA's real rule file
(`NAA/parsing-rules/br_requirements.yml`, ADR-0001): `id_pattern`/
`id_format`, `title_from`, `category_signals`, `named_extractions`,
`context` collection flags. Not chunking parameters. Regex rules take no
LLM prompts and remain deterministic pattern matching (ADR-0001); the
opt-in `context.prose_extraction` block below is the one exception,
scoped to prose content only (ADR-0018).

Each `category_signal`/`named_extraction` entry carries a stable,
generated `id` distinct from its editable `name` (ADR-0005) — the future
join key for `corrections.originating_rule_id` (spec §6.4). Nothing
consumes the id yet; `RULE_FILE_SCHEMA` and `validate_rule_file` just make
sure every rule file has one, and that it's unique, so the join key is
correct from day one. `context.prose_extraction`'s `id` shares this same
id-namespace (ADR-0018) — it becomes the `rule_id` stamped on every
entity/relationship the prose-extraction path produces.
"""

from __future__ import annotations

import importlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml
from jsonschema import Draft202012Validator

from app.pipeline.value_names import ENTITY_TYPE_NAMES, FLAG_NAMES, RELATIONSHIP_TYPE_NAMES

_kg_schema = importlib.import_module("kg-schema")

# Regex flags are free text ("IGNORECASE|MULTILINE"); the page offers the one
# rule files use, and keeps any other value.
_FLAG_CHOICES: dict[str, Any] = {"x-suggestions": list(FLAG_NAMES), "x-value-text": FLAG_NAMES}

_STABLE_ID_ENTRY_PROPERTIES: dict[str, Any] = {
    "id": {
        "title": "Rule ID",
        "description": "Generated when the rule is created, and never changes.",
        "type": "string",
        "minLength": 1,
    },
    "name": {
        "title": "Name",
        "description": "What this rule is called in the graph.",
        "type": "string",
        "minLength": 1,
    },
    "pattern": {
        "title": "Text to match",
        "description": "A regular expression, such as VW_[A-Z_]+ for names starting VW_.",
        "type": "string",
        "minLength": 1,
        "x-kind": "pattern",
    },
    "flags": {
        "title": "Matching options",
        "description": "Whether upper and lower case must match.",
        "type": "string",
        **_FLAG_CHOICES,
    },
}

CATEGORY_SIGNAL_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["id", "name", "pattern"],
    "properties": _STABLE_ID_ENTRY_PROPERTIES,
    "additionalProperties": False,
}

NAMED_EXTRACTION_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["id", "name", "pattern"],
    "properties": {
        **_STABLE_ID_ENTRY_PROPERTIES,
        "group": {
            "title": "Part of the match to keep",
            "description": "0 keeps the whole match; 1 keeps what the first brackets matched.",
            "type": "integer",
            "minimum": 0,
        },
        "transform": {
            "title": "Change the case",
            "description": "Writes every value in capitals or small letters.",
            "type": "string",
            "enum": ["", "uppercase", "lowercase"],
            "x-value-text": {"uppercase": "in capitals", "lowercase": "in lower case"},
        },
        "filter": {
            "title": "Leave out",
            "description": "Drops some of the values found.",
            "type": "string",
            "enum": ["", "no_spaces"],
            "x-value-text": {"no_spaces": "only values without spaces"},
        },
        "deduplicate": {
            "title": "Remove duplicates",
            "description": "Keep each value once.",
            "type": "boolean",
        },
        "sort": {"title": "Sort values", "description": "Keep the values in order.", "type": "boolean"},
    },
    "additionalProperties": False,
}

_HEADER_NAMES: dict[str, Any] = {
    "type": "array",
    "items": {"type": "string", "minLength": 1},
    "minItems": 1,
}
_COLUMN_NUMBER: dict[str, Any] = {"type": "integer", "minimum": 1}

# One branch per `kind` of layout (ADR-0049). A branch's `x-line`,
# `x-line-parts` and its properties' `x-line` are how the Rules summary words it.
def _layout_schema(
    kind: str, title: str, line: str, parts: list[dict[str, Any]], settings: dict[str, Any], required: tuple[str, ...] = ()
) -> dict[str, Any]:
    """The branch of `layouts` for one `kind`: what every layout has, and its
    own `settings`."""
    return {
        "title": title,
        "type": "object",
        "required": ["id", "name", "kind", *required],
        "x-line": "{name}: " + line,
        "x-line-parts": [*parts, {"settings": ["id_pattern"]}],
        "properties": {
            "id": _STABLE_ID_ENTRY_PROPERTIES["id"],
            "name": {
                "title": "Name",
                "description": "What this layout is called.",
                "type": "string",
                "minLength": 1,
            },
            "kind": {
                "title": "Kind of layout",
                "description": "How this layout's requirements are written.",
                "type": "string",
                "const": kind,
            },
            **settings,
            "id_pattern": {
                "title": "How requirement IDs look",
                "description": "Only for this layout; the matching options and spelling above then don't apply.",
                "type": "string",
                "minLength": 1,
                "x-kind": "pattern",
                "x-line": "IDs like {value}",
            },
            "id_format": {
                "title": "How IDs are written in the graph",
                "description": "Turns every match into one spelling. An ID without the number part stays as found.",
                "type": "string",
            },
            "id_flags": {
                "title": "Upper and lower case in IDs",
                "description": "Ignoring case matches br01 as well as BR01.",
                "type": "string",
                **_FLAG_CHOICES,
            },
        },
        "additionalProperties": False,
    }


TABLE_LAYOUT_SCHEMA = _layout_schema(
    "table",
    "A table with one requirement per row",
    "table rows",
    # For each column: the settings that can say where it is, then what is
    # said when neither is set.
    [
        {"settings": ["id_headers", "id_column"], "default": "ID in column 1"},
        {"settings": ["text_headers", "text_column"], "default": "text in the next cell"},
    ],
    {
        "id_headers": {
            "title": "ID column headers",
            "description": "Names the ID column goes by.",
            "x-line": "ID under {value}",
            **_HEADER_NAMES,
        },
        "text_headers": {
            "title": "Text column headers",
            "description": "Names the column with the requirement's text goes by.",
            "x-line": "text under {value}",
            **_HEADER_NAMES,
        },
        "id_column": {
            "title": "ID column number",
            "description": "Counted from 1, for tables with no header row.",
            "x-line": "ID in column {value}",
            **_COLUMN_NUMBER,
        },
        "text_column": {
            "title": "Text column number",
            "description": "Counted from 1. Without it, the cell after the ID.",
            "x-line": "text in column {value}",
            **_COLUMN_NUMBER,
        },
    },
)

CARD_LAYOUT_SCHEMA = _layout_schema(
    "card",
    "A small table for each requirement",
    "a table for each requirement",
    [{"settings": ["id_labels"]}, {"settings": ["text_labels"]}],
    {
        "id_labels": {
            "title": "ID labels",
            "description": "Names of the cell that stands before the ID.",
            "x-line": "ID beside {value}",
            **_HEADER_NAMES,
        },
        "text_labels": {
            "title": "Text labels",
            "description": "Names of the cell that stands before the requirement's text.",
            "x-line": "text beside {value}",
            **_HEADER_NAMES,
        },
    },
    required=("id_labels", "text_labels"),
)

HEADING_LAYOUT_SCHEMA = _layout_schema(
    "heading",
    "A heading that starts with the ID",
    "headings that start with an ID, and what is under them",
    [],
    {},
)

PARAGRAPH_LAYOUT_SCHEMA = _layout_schema(
    "paragraph",
    "A paragraph or list item that starts with the ID",
    "paragraphs and list items that start with an ID",
    [{"settings": ["reads_on"]}],
    {
        "reads_on": {
            "title": "Read on",
            "description": "Also take the paragraphs below, up to the next heading or requirement.",
            "type": "boolean",
            "default": False,
            "x-line": "with the paragraphs below",
        },
    },
)

PROSE_EXTRACTION_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["id"],
    "properties": {
        "enabled": {
            "title": "Read prose with a local model",
            "description": "A local model also reads the text around your tables.",
            "type": "boolean",
        },
        "id": {
            "title": "Rule ID",
            "description": "Stamped on everything the model finds.",
            "type": "string",
            "minLength": 1,
        },
        "target_entity_types": {
            "title": "Types of thing to find",
            "description": "The model only reports these.",
            "type": "array",
            "items": {
                "type": "string",
                "enum": list(_kg_schema.ENTITY_TYPES),
                "x-value-text": ENTITY_TYPE_NAMES,
            },
        },
        "target_relationship_types": {
            "title": "Types of link to find",
            "description": "The model only reports these.",
            "type": "array",
            "items": {
                "type": "string",
                "enum": list(_kg_schema.RELATIONSHIP_TYPES),
                "x-value-text": RELATIONSHIP_TYPE_NAMES,
            },
        },
    },
    "additionalProperties": False,
}

RULE_FILE_SCHEMA: dict[str, Any] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "title": "Knotlore docx parsing rule file",
    "type": "object",
    "required": ["name", "node_label", "id_pattern"],
    # The Rules page's wording and order (#155).
    "x-order": [
        "name",
        "id_pattern",
        "node_label",
        "title_from",
        "layouts",
        "category_signals",
        "named_extractions",
        "id_format",
        "id_flags",
        "context",
    ],
    "x-summary": [
        "These rules are called {name}.",
        "Knotlore will read each table row whose ID looks like {id_pattern}.",
        "Each row becomes a {node_label}.",
        "Its title comes from {title_from}.",
    ],
    # Instead of `x-summary` when the setting named here is set. A sentence
    # that is only a list setting shows one line for each of its entries.
    "x-summary-when": {
        "layouts": [
            "These rules are called {name}.",
            "Knotlore will read your documents with these layouts, trying them in order.",
            "{layouts}",
            "Unless a layout says otherwise, IDs look like {id_pattern}.",
            "Each requirement becomes a {node_label}.",
            "Its title comes from {title_from}.",
        ],
    },
    "properties": {
        "name": {
            "title": "Config name",
            "description": "What this set of rules is called in Knotlore.",
            "type": "string",
            "minLength": 1,
            "x-essential": True,
            "x-question": "What should this config be called?",
            "x-example": "Billing spec rules",
        },
        "node_label": {
            "title": "What each requirement becomes",
            "x-suggestions": list(ENTITY_TYPE_NAMES),
            "x-value-text": ENTITY_TYPE_NAMES,
            "description": "The type each requirement gets in the graph.",
            "type": "string",
            "minLength": 1,
            "x-essential": True,
            "x-question": "What is each one: a requirement, a rule, a decision?",
            "x-example": "Requirement",
        },
        "id_pattern": {
            "title": "How requirement IDs look",
            "description": "Text that looks like this is read as a requirement's ID.",
            "type": "string",
            "minLength": 1,
            "x-kind": "pattern",
            "x-essential": True,
            "x-question": "How do requirement IDs look in your spec's tables?",
            "x-example": "BR01, BR 2",
        },
        "id_flags": {
            "title": "Upper and lower case in IDs",
            "description": "Ignoring case matches br01 as well as BR01.",
            "type": "string",
            **_FLAG_CHOICES,
            "x-essential": False,
            "x-default-text": "Case matters",
        },
        "id_format": {
            "title": "How IDs are written in the graph",
            "description": "Turns every match into one spelling. An ID without the number part stays as found.",
            "type": "string",
            "x-essential": False,
            "x-example": "BR{:02d} writes 1 as BR01",
            "x-default-text": "As found",
        },
        "title_from": {
            "title": "Where the title comes from",
            "description": "The first line of the requirement's text, or else its ID.",
            "type": "string",
            "minLength": 1,
            "x-essential": True,
            "x-question": "Where should each requirement's title come from?",
            "x-default-text": "the first line of the requirement's text",
            # Anything but `first_line` leaves the ID as the title.
            "x-suggestions": ["first_line", "id"],
            "x-value-text": {"first_line": "the first line of the requirement's text", "id": "its requirement ID"},
        },
        "layouts": {
            "title": "Layouts",
            "description": "Ways your documents write requirements, tried in this order.",
            "type": "array",
            "minItems": 1,
            "items": {
                "oneOf": [TABLE_LAYOUT_SCHEMA, CARD_LAYOUT_SCHEMA, HEADING_LAYOUT_SCHEMA, PARAGRAPH_LAYOUT_SCHEMA]
            },
            "x-essential": False,
            # Not listed with the other settings: the summary has its own section for them.
            "x-hide-unset": True,
        },
        "category_signals": {
            "title": "Categories",
            "description": "A requirement gets a category when its text matches.",
            "type": "array",
            "items": CATEGORY_SIGNAL_SCHEMA,
            "x-essential": False,
            "x-example": "mentions VW_… → SQL view",
            "x-line": "Mentions “{pattern}” → category {name}",
        },
        "named_extractions": {
            "title": "Things to collect",
            "description": "Values found in a requirement's text are kept as a list on it.",
            "type": "array",
            "items": NAMED_EXTRACTION_SCHEMA,
            "x-essential": False,
            "x-example": "view names, quoted field names",
            "x-line": "Collects {name}: text like “{pattern}”",
        },
        "context": {
            "title": "Also read",
            "description": "Whether paragraphs and other tables around requirements are read too.",
            "type": "object",
            "x-essential": False,
            "x-default-text": "Paragraphs and other tables",
            "properties": {
                "include_paragraphs": {
                    "title": "Paragraphs",
                    "description": "Read the text between tables as context.",
                    "type": "boolean",
                    "default": True,
                },
                "include_non_br_tables": {
                    "title": "Other tables",
                    "description": "Read tables that hold no requirements as context.",
                    "type": "boolean",
                    "default": True,
                },
                "prose_extraction": {
                    "title": "Prose extraction (local model)",
                    "description": "Optional, and off unless enabled.",
                    **PROSE_EXTRACTION_SCHEMA,
                },
            },
            "additionalProperties": False,
        },
    },
    "additionalProperties": False,
}


@dataclass(frozen=True)
class CategorySignal:
    """One `category_signals` entry: a regex evaluated against an item's
    body; all matching signals are collected (not first-match-wins)."""

    id: str
    name: str
    pattern: str
    flags: str = ""


@dataclass(frozen=True)
class NamedExtraction:
    """One `named_extractions` entry: a regex producing `{name: [values]}`
    per item, with optional group selection, value transform/filter, and
    dedup/sort post-processing."""

    id: str
    name: str
    pattern: str
    group: int = 0
    transform: str = ""
    filter: str = ""
    deduplicate: bool = False
    sort: bool = False
    flags: str = ""


@dataclass(frozen=True)
class ProseExtraction:
    """The opt-in `context.prose_extraction` block (ADR-0018): a local-LLM
    extraction pass over a docx document's already-collected prose text
    (`context.include_paragraphs`/`include_non_br_tables`), run alongside
    — not instead of — the regex path above. Disabled by default; an
    absent block parses to this dataclass's defaults, so existing rule
    files are unaffected.

    `id` follows the same stable-id pattern as `category_signals`/
    `named_extractions` (ADR-0005) and becomes the `rule_id` stamped on
    every entity/relationship this path produces. `target_entity_types`/
    `target_relationship_types` scope the LLM to a specific subset of
    `kg-schema`'s enum rather than the full vocabulary (ADR-0018)."""

    enabled: bool = False
    id: str = ""
    target_entity_types: tuple[str, ...] = ()
    target_relationship_types: tuple[str, ...] = ()


@dataclass(frozen=True)
class RuleContext:
    include_paragraphs: bool = True
    include_non_br_tables: bool = True
    prose_extraction: ProseExtraction = field(default_factory=ProseExtraction)


@dataclass(frozen=True, kw_only=True)
class Layout:
    """One `layouts` entry (ADR-0049). `id_pattern`, `id_format` and
    `id_flags` are what applies to this layout, its own or the rule file's."""

    id: str
    name: str
    id_pattern: str
    id_format: str = "{}"
    id_flags: str = ""

    @property
    def takes_more(self) -> bool:
        """Whether a requirement's text runs on into the paragraphs below."""
        return False


@dataclass(frozen=True, kw_only=True)
class TableLayout(Layout):
    """One requirement per row. A column is found by its header's names or by
    its number, counted from 1; with neither, the ID is in the first and the
    text in the cell after it."""

    id_headers: tuple[str, ...] = ()
    text_headers: tuple[str, ...] = ()
    id_column: int | None = None
    text_column: int | None = None


@dataclass(frozen=True, kw_only=True)
class CardLayout(Layout):
    """One requirement per table of label and value rows: the ID and the text
    are each in the cell after one of their labels."""

    id_labels: tuple[str, ...]
    text_labels: tuple[str, ...]


@dataclass(frozen=True, kw_only=True)
class HeadingLayout(Layout):
    """A heading that starts with the ID, and what is under it."""

    @property
    def takes_more(self) -> bool:
        return True


@dataclass(frozen=True, kw_only=True)
class ParagraphLayout(Layout):
    """A paragraph or list item that starts with the ID and, with `reads_on`,
    the paragraphs below it."""

    reads_on: bool = False

    @property
    def takes_more(self) -> bool:
        return self.reads_on


@dataclass(frozen=True)
class RuleFile:
    """A loaded, structured rule file — the parsed counterpart of the YAML
    on disk (spec §7's source of truth)."""

    name: str
    node_label: str
    id_pattern: str
    id_format: str = "{}"
    id_flags: str = ""
    title_from: str = "first_line"
    category_signals: tuple[CategorySignal, ...] = ()
    named_extractions: tuple[NamedExtraction, ...] = ()
    context: RuleContext = field(default_factory=RuleContext)
    # Tried in order. Empty: table rows, ID in the first cell, text in the next.
    layouts: tuple[Layout, ...] = ()


def validate_rule_file(raw: dict[str, Any]) -> None:
    """Validate a raw (YAML-loaded) rule file against `RULE_FILE_SCHEMA`
    and ADR-0005's id-stability requirement. Raises on the first problem
    found, same as `jsonschema.validate`."""
    Draft202012Validator(RULE_FILE_SCHEMA).validate(raw)
    _check_stable_ids_are_unique(raw)
    _check_one_way_to_each_column(raw)


def _check_one_way_to_each_column(raw: dict[str, Any]) -> None:
    for layout in raw.get("layouts", []):
        for part in ("id", "text"):
            if f"{part}_headers" in layout and f"{part}_column" in layout:
                raise ValueError(
                    f"layout {layout['name']!r} has both {part}_headers and {part}_column: give one of them"
                )


def _layout(entry: dict[str, Any], raw: dict[str, Any]) -> Layout:
    # A pattern of its own comes with its own spelling and flags, never the
    # rule file's, which belong to another pattern.
    inherited = entry if "id_pattern" in entry else {**raw, **entry}
    common: dict[str, Any] = {
        "id": entry["id"],
        "name": entry["name"],
        "id_pattern": inherited["id_pattern"],
        "id_format": inherited.get("id_format", "{}"),
        "id_flags": inherited.get("id_flags", ""),
    }
    kind = entry["kind"]
    if kind == "card":
        return CardLayout(**common, id_labels=tuple(entry["id_labels"]), text_labels=tuple(entry["text_labels"]))
    if kind == "heading":
        return HeadingLayout(**common)
    if kind == "paragraph":
        return ParagraphLayout(**common, reads_on=entry.get("reads_on", False))
    return TableLayout(
        **common,
        id_headers=tuple(entry.get("id_headers", ())),
        text_headers=tuple(entry.get("text_headers", ())),
        id_column=entry.get("id_column"),
        text_column=entry.get("text_column"),
    )


def _check_stable_ids_are_unique(raw: dict[str, Any]) -> None:
    entries = [
        *raw.get("layouts", []),
        *raw.get("category_signals", []),
        *raw.get("named_extractions", []),
    ]
    prose_extraction_raw = raw.get("context", {}).get("prose_extraction")
    if prose_extraction_raw is not None:
        entries.append(prose_extraction_raw)

    seen: set[str] = set()
    for entry in entries:
        entry_id = entry["id"]
        if entry_id in seen:
            raise ValueError(
                f"duplicate rule id {entry_id!r} in rule file {raw.get('name', '')!r} — "
                "ids must be unique (ADR-0005), they are the correction-analytics join key"
            )
        seen.add(entry_id)


def rule_file_from_dict(raw: dict[str, Any]) -> RuleFile:
    """Build a validated `RuleFile` from an already-loaded dict -- the
    dict-input counterpart to `load_rule_file`'s path-input, so a preview
    run built from `ConfigsStore` data (`app/api/preview.py`, ticket #9)
    and a job/CLI run built from a path on disk go through the exact same
    validation and construction and can never drift apart."""
    validate_rule_file(raw)

    context_raw = raw.get("context", {})
    prose_extraction_raw = context_raw.get("prose_extraction")
    prose_extraction = (
        ProseExtraction(
            enabled=prose_extraction_raw.get("enabled", False),
            id=prose_extraction_raw["id"],
            target_entity_types=tuple(prose_extraction_raw.get("target_entity_types", [])),
            target_relationship_types=tuple(
                prose_extraction_raw.get("target_relationship_types", [])
            ),
        )
        if prose_extraction_raw is not None
        else ProseExtraction()
    )

    return RuleFile(
        name=raw["name"],
        node_label=raw["node_label"],
        id_pattern=raw["id_pattern"],
        id_format=raw.get("id_format", "{}"),
        id_flags=raw.get("id_flags", ""),
        title_from=raw.get("title_from", "first_line"),
        category_signals=tuple(
            CategorySignal(id=s["id"], name=s["name"], pattern=s["pattern"], flags=s.get("flags", ""))
            for s in raw.get("category_signals", [])
        ),
        named_extractions=tuple(
            NamedExtraction(
                id=e["id"],
                name=e["name"],
                pattern=e["pattern"],
                group=e.get("group", 0),
                transform=e.get("transform", ""),
                filter=e.get("filter", ""),
                deduplicate=e.get("deduplicate", False),
                sort=e.get("sort", False),
                flags=e.get("flags", ""),
            )
            for e in raw.get("named_extractions", [])
        ),
        context=RuleContext(
            include_paragraphs=context_raw.get("include_paragraphs", True),
            include_non_br_tables=context_raw.get("include_non_br_tables", True),
            prose_extraction=prose_extraction,
        ),
        layouts=tuple(_layout(entry, raw) for entry in raw.get("layouts", [])),
    )


def load_rule_file(path: str) -> RuleFile:
    """Load and validate a docx rule file from YAML (spec §7)."""
    with Path(path).open(encoding="utf-8") as f:
        raw: dict[str, Any] = yaml.safe_load(f)

    return rule_file_from_dict(raw)
