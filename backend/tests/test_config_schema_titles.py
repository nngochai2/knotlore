"""Every field of every config schema has a human `title`, so the Rules form
never labels a field with its raw key (#85). Titles are display-only."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest

from app.pipeline.rules.schema import RULE_FILE_SCHEMA
from app.pipeline.sources.azure_devops.config import AZURE_DEVOPS_CONFIG_SCHEMA
from app.pipeline.sources.git.config import GIT_CONFIG_SCHEMA
from app.pipeline.sources.obsidian_schema import OBSIDIAN_CONFIG_SCHEMA


def _properties(schema: dict[str, Any], path: str = "") -> Iterator[tuple[str, dict[str, Any]]]:
    """Every declared property, however deeply nested, with where it is."""
    for key, child in schema.get("properties", {}).items():
        yield f"{path}/{key}", child
        yield from _properties(child, f"{path}/{key}")
    for keyword in ("items", "additionalProperties"):
        if isinstance(schema.get(keyword), dict):
            yield from _properties(schema[keyword], f"{path}/{keyword}")
    for index, branch in enumerate(schema.get("oneOf", [])):
        yield from _properties(branch, f"{path}/oneOf/{index}")


@pytest.mark.parametrize(
    "schema",
    [RULE_FILE_SCHEMA, OBSIDIAN_CONFIG_SCHEMA, AZURE_DEVOPS_CONFIG_SCHEMA, GIT_CONFIG_SCHEMA],
    ids=["docx", "obsidian", "azure_devops", "git"],
)
def test_every_property_has_a_title(schema: dict[str, Any]) -> None:
    properties = list(_properties(schema))

    assert properties
    assert [path for path, child in properties if not child.get("title")] == []


def test_both_azure_devops_auth_branches_have_a_title() -> None:
    branches = AZURE_DEVOPS_CONFIG_SCHEMA["properties"]["auth"]["oneOf"]

    assert [branch.get("title") for branch in branches] == ["Access token", "Username and password"]
