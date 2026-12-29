"""The annotations the Rules page renders its guided questions and readable
summary from (#155): the wording has one source, the config schemas.

A *setting* is what the page shows as one value: a property of the schema,
or, under an `x-group` object, one of that object's properties."""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import Any

import pytest

from app.pipeline.rules.schema import RULE_FILE_SCHEMA
from app.pipeline.sources.azure_devops.config import AZURE_DEVOPS_CONFIG_SCHEMA
from app.pipeline.sources.git.config import GIT_CONFIG_SCHEMA
from app.pipeline.sources.obsidian_schema import OBSIDIAN_CONFIG_SCHEMA

SCHEMAS = {
    "docx": RULE_FILE_SCHEMA,
    "obsidian": OBSIDIAN_CONFIG_SCHEMA,
    "azure_devops": AZURE_DEVOPS_CONFIG_SCHEMA,
    "git": GIT_CONFIG_SCHEMA,
}

# In the order the guided questions ask them.
ESSENTIAL = {
    "docx": ["name", "id_pattern", "node_label", "title_from"],
    "obsidian": ["name", "include_folders", "main_folder", "tags_folder", "subfolder_type_map"],
    "azure_devops": ["name", "area_paths", "requirement_id.pattern", "code_roots", "auth"],
    "git": ["name", "code_roots", "issue_keys", "requirement_id.pattern"],
}


def _settings(schema: dict[str, Any], prefix: str = "") -> Iterator[tuple[str, dict[str, Any]]]:
    for key, child in schema["properties"].items():
        if child.get("x-group"):
            yield from _settings(child, f"{prefix}{key}.")
        else:
            yield f"{prefix}{key}", child


def _properties(schema: dict[str, Any], path: str = "") -> Iterator[tuple[str, dict[str, Any]]]:
    for key, child in schema.get("properties", {}).items():
        yield f"{path}/{key}", child
        yield from _properties(child, f"{path}/{key}")
    for keyword in ("items", "additionalProperties"):
        if isinstance(schema.get(keyword), dict):
            yield from _properties(schema[keyword], f"{path}/{keyword}")
    for index, branch in enumerate(schema.get("oneOf", [])):
        yield from _properties(branch, f"{path}/oneOf/{index}")


@pytest.mark.parametrize("source_type", SCHEMAS)
def test_essential_settings_are_marked_and_ask_a_question(source_type: str) -> None:
    schema = SCHEMAS[source_type]
    settings = dict(_settings(schema))

    essential = [path for path in schema["x-order"] if settings[path]["x-essential"]]

    assert essential == ESSENTIAL[source_type]
    assert [path for path in essential if not settings[path].get("x-question", "").endswith("?")] == []


@pytest.mark.parametrize("source_type", SCHEMAS)
def test_x_order_lists_every_setting_once(source_type: str) -> None:
    schema = SCHEMAS[source_type]

    assert sorted(schema["x-order"]) == sorted(path for path, _ in _settings(schema))


@pytest.mark.parametrize("source_type", SCHEMAS)
def test_every_property_has_a_title_and_help(source_type: str) -> None:
    missing = [
        path
        for path, child in _properties(SCHEMAS[source_type])
        if not child.get("title") or not child.get("description")
    ]

    assert missing == []


@pytest.mark.parametrize("source_type", SCHEMAS)
def test_no_title_is_a_raw_key(source_type: str) -> None:
    raw = [
        path
        for path, child in _properties(SCHEMAS[source_type])
        if "_" in child["title"] or re.search(r"(?i)\b(wiql where|ca bundle|diff globs)\b", child["title"])
    ]

    assert raw == []


@pytest.mark.parametrize("source_type", SCHEMAS)
def test_summary_sentences_name_real_settings(source_type: str) -> None:
    schema = SCHEMAS[source_type]
    named = [path for sentence in schema["x-summary"] for path in re.findall(r"\{([^}]+)\}", sentence)]

    assert len(named) == len(set(named))
    assert set(named) <= set(schema["x-order"])
    # Every essential setting is in a sentence, so the summary shows it.
    assert set(ESSENTIAL[source_type]) <= set(named)


def _nodes(node: Any) -> Iterator[dict[str, Any]]:
    if isinstance(node, dict):
        yield node
    for child in node.values() if isinstance(node, dict) else node if isinstance(node, list) else []:
        yield from _nodes(child)


@pytest.mark.parametrize("source_type", SCHEMAS)
def test_every_offered_value_has_a_plain_name(source_type: str) -> None:
    unnamed = [
        value
        for node in _nodes(SCHEMAS[source_type])
        for keyword, names in (
            ("enum", "x-value-text"),
            ("x-choices", "x-value-text"),
            ("x-suggestions", "x-value-text"),
            ("x-key-choices", "x-key-text"),
        )
        for value in node.get(keyword, [])
        if value and not node.get(names, {}).get(value)
    ]

    assert unnamed == []
