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
    "properties": {
        "name": {"title": "Name", "type": "string", "minLength": 1},
        "include_folders": {
            "title": "Folders to include",
            "type": "array",
            "items": {"type": "string", "minLength": 1},
        },
        "tags_folder": {"title": "Tags folder", "type": "string", "minLength": 1},
        "main_folder": {"title": "Main folder", "type": "string", "minLength": 1},
        "subfolder_type_map": {
            "title": "Types by subfolder",
            "type": "object",
            "additionalProperties": {"type": "string", "minLength": 1},
        },
        "type_signals": {
            "title": "Type signals",
            "type": "object",
            "additionalProperties": {
                "type": "array",
                "items": {"type": "string", "minLength": 1},
            },
        },
        "rel_keywords": {
            "title": "Relationship keywords",
            "type": "object",
            "additionalProperties": {"type": "string", "minLength": 1},
        },
        # Optional (ADR-0043): which YAML frontmatter keys type a note and
        # which are copied onto its entity. Absent = no frontmatter typing.
        "frontmatter": {
            "title": "Frontmatter",
            "type": "object",
            "properties": {
                "type_key": {"title": "Type property", "type": "string", "minLength": 1},
                "type_map": {
                    "title": "Type values",
                    "type": "object",
                    "additionalProperties": {"type": "string", "minLength": 1},
                },
                "property_keys": {
                    "title": "Properties to keep",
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
