"""JSON Schema for Obsidian source configs (spec §7; ADR-0004).

Describes `ObsidianSourceConfig`'s shape (`sources/obsidian.py`) — the
classification config NAA hardcoded in `pipeline/src/config.py` (folder->type
map, keyword signals, relationship-inference keywords, included folders)
moved into per-vault YAML instead (ADR-0004). Lives in its own module
rather than alongside `ObsidianSourceConfig`/`load_config` because its only
consumer is the Configs API's validated write path (`app/configs/store.py`)
— `load_config` itself is unchanged and doesn't validate on load, matching
its behavior before this schema existed.

`name` is optional and display-only (the Configs API falls back to the
config's id when absent); every other field mirrors `ObsidianSourceConfig`.
"""

from __future__ import annotations

import importlib
from typing import Any

from jsonschema import Draft202012Validator, ValidationError

from app.pipeline.value_names import ENTITY_TYPE_NAMES, RELATIONSHIP_TYPE_NAMES

_kg_schema = importlib.import_module("kg-schema")

# Entity property names a frontmatter key must never be copied onto (#60): the
# mandatory provenance properties, which the sink merges over the node, and the
# adapter's own properties.
RESERVED_PROPERTY_NAMES: frozenset[str] = frozenset(_kg_schema.MANDATORY_PROPERTY_NAMES) | {
    "id",
    "name",
    "subfolder",
    "status",
    "header_created_at",
}

_ENTITY_CHOICES: dict[str, Any] = {
    "x-choices": list(_kg_schema.ENTITY_TYPES),
    "x-value-text": ENTITY_TYPE_NAMES,
}

OBSIDIAN_CONFIG_SCHEMA: dict[str, Any] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "title": "Knotlore Obsidian source config",
    "type": "object",
    "required": [
        "include_folders",
        "tags_folder",
        "main_folder",
        "subfolder_type_map",
        "type_signals",
        "rel_keywords",
    ],
    # The Rules page's wording and order (#155). `x-choices` and
    # `x-key-choices` are what its editors offer; they validate nothing.
    "x-order": [
        "name",
        "include_folders",
        "main_folder",
        "tags_folder",
        "subfolder_type_map",
        "rel_keywords",
        "type_signals",
        "frontmatter",
    ],
    "x-summary": [
        "These rules are called {name}.",
        "Knotlore will read the notes in {include_folders}.",
        "Your main notes are in {main_folder}, and your tag notes in {tags_folder}.",
        "Notes get a type from their folder: {subfolder_type_map}",
    ],
    "properties": {
        "name": {
            "title": "Config name",
            "description": "What this set of rules is called in Knotlore.",
            "type": "string",
            "minLength": 1,
            "x-essential": True,
            "x-question": "What should this config be called?",
            "x-example": "Team vault rules",
            "x-default-text": "the name of their file",
        },
        "include_folders": {
            "title": "Folders to read",
            "description": "Only notes in these folders become part of the graph.",
            "type": "array",
            "items": {"type": "string", "minLength": 1},
            "x-essential": True,
            "x-question": "Which folders hold the notes you want in the graph?",
            "x-example": "6 - Main Notes, 3 - Tags",
            "x-default-text": "no folders yet",
        },
        "tags_folder": {
            "title": "Tags folder",
            "description": "Notes here are tags. A note's Tags: line links to them.",
            "type": "string",
            "minLength": 1,
            "x-essential": True,
            "x-question": "Which folder holds your tag notes?",
            "x-example": "3 - Tags",
        },
        "main_folder": {
            "title": "Main notes folder",
            "description": "Where your notes live. Its subfolders can set a note's type.",
            "type": "string",
            "minLength": 1,
            "x-essential": True,
            "x-question": "Which folder holds your main notes?",
            "x-example": "6 - Main Notes",
        },
        "subfolder_type_map": {
            "title": "Note types by folder",
            "description": "Notes in these subfolders get this type. Others are plain notes.",
            "type": "object",
            "additionalProperties": {"type": "string", "minLength": 1, **_ENTITY_CHOICES},
            "x-essential": True,
            "x-question": "Do any folders hold one kind of note?",
            "x-example": "architecture → Architecture",
            "x-line": "{key}/ → {value}",
            "x-default-text": "none, every note is a plain note",
        },
        "type_signals": {
            "title": "Words that hint a note's type",
            "description": "A note with these words gets this type, unless its folder sets one.",
            "type": "object",
            "additionalProperties": {
                "type": "array",
                "items": {"type": "string", "minLength": 1},
            },
            "x-key-choices": list(_kg_schema.ENTITY_TYPES),
            "x-key-text": ENTITY_TYPE_NAMES,
            "x-essential": False,
            "x-example": "bug, fix → Task",
            "x-line": "{value} → {key}",
            "x-default-text": "None",
        },
        "rel_keywords": {
            "title": "Phrases that name a link",
            "description": "When a line says depends on [[Payments]], that link becomes Depends on.",
            "type": "object",
            "additionalProperties": {
                "type": "string",
                "minLength": 1,
                "x-choices": list(_kg_schema.RELATIONSHIP_TYPES),
                "x-value-text": RELATIONSHIP_TYPE_NAMES,
            },
            "x-essential": False,
            "x-example": "depends on → Depends on",
            "x-line": "“{key} [[…]]” → {value}",
            "x-default-text": "None: every link is a plain link",
        },
        # Optional (ADR-0043): which YAML frontmatter keys type a note and
        # which are copied onto its entity. Absent = no frontmatter typing.
        "frontmatter": {
            "title": "Note properties (frontmatter)",
            "description": "Which property sets a note's type, and which properties to keep on it.",
            "type": "object",
            "x-essential": False,
            "x-example": "type: adr → Decision",
            "x-default-text": "Not used",
            "properties": {
                "type_key": {
                    "title": "Property that sets the type",
                    "description": "The frontmatter property that says what kind of note it is.",
                    "type": "string",
                    "minLength": 1,
                },
                "type_map": {
                    "title": "What its values mean",
                    "description": "Each value of that property, and the type it gives.",
                    "type": "object",
                    "additionalProperties": {"type": "string", "minLength": 1, **_ENTITY_CHOICES},
                },
                "property_keys": {
                    "title": "Properties to keep",
                    "description": "Frontmatter properties copied onto the note.",
                    "type": "array",
                    "items": {"type": "string", "minLength": 1},
                },
            },
            "additionalProperties": False,
        },
    },
    "additionalProperties": False,
}

# Checks that apply only when a config is saved, kept out of
# `OBSIDIAN_CONFIG_SCHEMA` on purpose (ADR-0003 amendment, ADR-0043):
# ADR-0002 says a vault's classification config maps notes onto a type already
# in kg-schema's enum, and a frontmatter property key must be an identifier
# (and not reserved, checked in `validate_obsidian_config`). the Configs API recognizes a saved file
# as an Obsidian config by whether it validates against that schema
# (`configs/store.py:detect_source_type`), so an enum there would make a config
# saved before the enum was enforced vanish from the API instead of failing
# the save that tries to rewrite it. Same for the key pattern.
_ENTITY_TYPE: dict[str, Any] = {"type": "string", "enum": list(_kg_schema.ENTITY_TYPES)}
_WRITE_PATH_SCHEMA: dict[str, Any] = {
    "properties": {
        "subfolder_type_map": {"additionalProperties": _ENTITY_TYPE},
        "type_signals": {"propertyNames": _ENTITY_TYPE},
        "frontmatter": {
            "properties": {
                "type_map": {"additionalProperties": _ENTITY_TYPE},
                "property_keys": {"items": {"pattern": "^[A-Za-z_][A-Za-z0-9_]*$"}},
            },
        },
    },
}


def validate_obsidian_config(raw: dict[str, Any]) -> None:
    """Validate a raw (YAML-loaded) Obsidian source config against
    `OBSIDIAN_CONFIG_SCHEMA`, then its mapped types against kg-schema's
    entity types. Raises on the first problem found, same as
    `jsonschema.validate` (mirrors `rules/schema.py`'s `validate_rule_file`)."""
    Draft202012Validator(OBSIDIAN_CONFIG_SCHEMA).validate(raw)
    Draft202012Validator(_WRITE_PATH_SCHEMA).validate(raw)
    for i, key in enumerate(raw.get("frontmatter", {}).get("property_keys", ())):
        if key in RESERVED_PROPERTY_NAMES:
            raise ValidationError(
                f"{key!r} is reserved and can't be copied from frontmatter onto an entity",
                path=["frontmatter", "property_keys", i],
            )
