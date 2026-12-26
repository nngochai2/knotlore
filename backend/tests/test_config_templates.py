"""Default rules per source type (#152): the Ingest wizard's "Start from the
default rules for this source" creates a config from one of these, and the
config list says how many rules each config has."""

from __future__ import annotations

import re
import shutil
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

import pytest
from fastapi.testclient import TestClient

from app.configs.templates import CONFIG_TEMPLATES, rule_count
from app.main import create_app
from app.pipeline.registry import SOURCES

FIXTURES_DIR = Path(__file__).parent / "fixtures"


@contextmanager
def _client(configs_dir: Path) -> Iterator[TestClient]:
    app = create_app(db_path=":memory:", configs_dir=str(configs_dir), plugin_dirs=[], env={})
    with TestClient(app) as client:
        yield client


def test_every_registered_source_type_has_a_template() -> None:
    assert set(CONFIG_TEMPLATES) == set(SOURCES)


@pytest.mark.parametrize("source_type", sorted(CONFIG_TEMPLATES))
def test_a_template_saves_as_a_valid_config(tmp_path: Path, source_type: str) -> None:
    with _client(tmp_path) as client:
        template = client.get(f"/api/config-templates/{source_type}")
        assert template.status_code == 200, template.text
        body = template.json()
        assert body["source_type"] == source_type

        data = {**body["data"], "name": "My vault"}
        created = client.post("/api/configs", json={"id": "my-vault", "source_type": source_type, "data": data})
        assert created.status_code == 201, created.text
        assert created.json()["source_type"] == source_type
        assert created.json()["title"] == "My vault"


def test_a_template_is_a_copy(tmp_path: Path) -> None:
    with _client(tmp_path) as client:
        client.get("/api/config-templates/docx").json()["data"]["category_signals"].clear()
    assert CONFIG_TEMPLATES["docx"]["category_signals"]


def test_an_unknown_source_type_has_no_template(tmp_path: Path) -> None:
    with _client(tmp_path) as client:
        assert client.get("/api/config-templates/nope").status_code == 404


def test_the_config_list_counts_each_configs_rules(tmp_path: Path) -> None:
    for name in ("br_requirements.yml", "obsidian_config.yml", "azure_devops_config.yml"):
        shutil.copy(FIXTURES_DIR / name, tmp_path / name)
    with _client(tmp_path) as client:
        configs = {c["id"]: c for c in client.get("/api/configs").json()["configs"]}

    # 3 category signals + 2 named extractions.
    assert configs["br_requirements"]["rule_count"] == 5
    # 4 folder types + 4 type signals + 12 relationship keywords.
    assert configs["obsidian_config"]["rule_count"] == 20
    # The requirement ID pattern + 1 code root.
    assert configs["azure_devops_config"]["rule_count"] == 2


def test_rule_count_of_an_empty_config() -> None:
    assert rule_count("docx", {}) == 0
    assert rule_count("obsidian", {}) == 0
    assert rule_count("azure_devops", {}) == 0
    assert rule_count("unknown", {"anything": 1}) == 0


def _read_id(pattern: str, fmt: str, text: str, search: bool = False) -> str | None:
    """What a template's requirement ID rule makes of `text`, or None."""
    match = (re.search if search else re.match)(pattern, text, re.IGNORECASE)
    return fmt.format(int(match.group(1))) if match else None


def test_the_default_docx_rules_read_one_requirement_prefix_only() -> None:
    docx = CONFIG_TEMPLATES["docx"]
    assert _read_id(docx["id_pattern"], docx["id_format"], "REQ05") == "REQ05"
    assert _read_id(docx["id_pattern"], docx["id_format"], "REQ 7") == "REQ07"
    # BR05 isn't REQ05: reading both as REQ05 would merge two requirements.
    assert _read_id(docx["id_pattern"], docx["id_format"], "BR05") is None


def test_the_default_azure_devops_rules_read_one_requirement_prefix_only() -> None:
    rule = CONFIG_TEMPLATES["azure_devops"]["requirement_id"]
    assert _read_id(rule["pattern"], rule["format"], "Implements REQ-5 today", search=True) == "REQ05"
    assert _read_id(rule["pattern"], rule["format"], "Implements BR-5 today", search=True) is None
