import pytest
from jsonschema import ValidationError

from app.pipeline.sources.obsidian_schema import validate_obsidian_config

VALID_CONFIG = {
    "include_folders": ["Project"],
    "tags_folder": "Tags",
    "main_folder": "Project",
    "subfolder_type_map": {"architecture": "ARCHITECTURE"},
    "type_signals": {"TASK": ["bug", "fix"]},
    "rel_keywords": {"depends on": "DEPENDS_ON"},
}


def test_validate_obsidian_config_accepts_a_valid_config():
    validate_obsidian_config(VALID_CONFIG)  # does not raise


def test_validate_obsidian_config_accepts_an_optional_name():
    validate_obsidian_config({**VALID_CONFIG, "name": "My vault"})  # does not raise


def test_validate_obsidian_config_rejects_missing_required_field():
    raw = {k: v for k, v in VALID_CONFIG.items() if k != "rel_keywords"}

    with pytest.raises(ValidationError):
        validate_obsidian_config(raw)


def test_validate_obsidian_config_rejects_unknown_properties():
    with pytest.raises(ValidationError):
        validate_obsidian_config({**VALID_CONFIG, "unexpected_field": True})


def test_validate_obsidian_config_accepts_the_rule_flow_and_decision_types():
    validate_obsidian_config(
        {
            **VALID_CONFIG,
            "subfolder_type_map": {"rules": "RULE", "flows": "FLOW", "decisions": "DECISION"},
            "type_signals": {"RULE": ["must"], "FLOW": ["process"], "DECISION": ["we decided"]},
        }
    )  # does not raise


def test_validate_obsidian_config_rejects_a_subfolder_mapped_to_a_type_outside_kg_schema():
    with pytest.raises(ValidationError):
        validate_obsidian_config({**VALID_CONFIG, "subfolder_type_map": {"rules": "BUSINESS_RULE"}})


def test_validate_obsidian_config_rejects_a_type_signal_for_a_type_outside_kg_schema():
    with pytest.raises(ValidationError):
        validate_obsidian_config({**VALID_CONFIG, "type_signals": {"BUSINESS_RULE": ["must"]}})


def test_validate_obsidian_config_rejects_wrong_type_for_rel_keywords():
    with pytest.raises(ValidationError):
        validate_obsidian_config({**VALID_CONFIG, "rel_keywords": ["not", "a", "map"]})


# ── frontmatter (#60, ADR-0043) ──────────────────────────────────────────

FRONTMATTER = {
    "type_key": "type",
    "type_map": {"business rule": "RULE", "architecture": "ARCHITECTURE"},
    "property_keys": ["domain", "last_verified"],
}


def test_validate_obsidian_config_accepts_a_frontmatter_section():
    validate_obsidian_config({**VALID_CONFIG, "frontmatter": FRONTMATTER})  # does not raise


def test_validate_obsidian_config_accepts_an_empty_frontmatter_section():
    validate_obsidian_config({**VALID_CONFIG, "frontmatter": {}})  # does not raise


def test_validate_obsidian_config_rejects_unknown_frontmatter_settings():
    with pytest.raises(ValidationError):
        validate_obsidian_config({**VALID_CONFIG, "frontmatter": {**FRONTMATTER, "status_key": "state"}})


def test_validate_obsidian_config_rejects_a_frontmatter_type_outside_kg_schema():
    with pytest.raises(ValidationError):
        validate_obsidian_config({**VALID_CONFIG, "frontmatter": {"type_map": {"rule": "BUSINESS_RULE"}}})


@pytest.mark.parametrize("key", ["origin", "source_doc", "schema_version", "status", "name", "subfolder"])
def test_validate_obsidian_config_rejects_a_reserved_property_key(key):
    with pytest.raises(ValidationError, match=f"'{key}' is reserved") as excinfo:
        validate_obsidian_config({**VALID_CONFIG, "frontmatter": {"property_keys": ["domain", key]}})
    assert list(excinfo.value.path) == ["frontmatter", "property_keys", 1]


@pytest.mark.parametrize("key", ["has space", "9starts", "a-b", ""])
def test_validate_obsidian_config_rejects_a_property_key_that_is_not_an_identifier(key):
    with pytest.raises(ValidationError):
        validate_obsidian_config({**VALID_CONFIG, "frontmatter": {"property_keys": [key]}})
