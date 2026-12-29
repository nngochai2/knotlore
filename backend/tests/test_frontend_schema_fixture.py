"""The frontend's Rules page tests render the real config schemas and default
rules (#155), from a snapshot this test keeps current. After changing a
schema or a template, regenerate it:

    REGEN_SCHEMA_FIXTURE=1 uv run --locked pytest tests/test_frontend_schema_fixture.py
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from app.configs.templates import CONFIG_TEMPLATES
from app.pipeline.rules.schema import RULE_FILE_SCHEMA
from app.pipeline.sources.azure_devops.config import AZURE_DEVOPS_CONFIG_SCHEMA
from app.pipeline.sources.git.config import GIT_CONFIG_SCHEMA
from app.pipeline.sources.obsidian_schema import OBSIDIAN_CONFIG_SCHEMA

FIXTURE = Path(__file__).parents[2] / "frontend" / "src" / "lib" / "config-schemas.fixture.json"


def test_the_frontend_has_the_current_schemas_and_templates() -> None:
    schemas = {
        "docx": RULE_FILE_SCHEMA,
        "obsidian": OBSIDIAN_CONFIG_SCHEMA,
        "azure_devops": AZURE_DEVOPS_CONFIG_SCHEMA,
        "git": GIT_CONFIG_SCHEMA,
    }
    current = {
        source_type: {"schema": schema, "template": CONFIG_TEMPLATES[source_type]}
        for source_type, schema in schemas.items()
    }
    text = json.dumps(current, indent=2, ensure_ascii=False) + "\n"
    if os.environ.get("REGEN_SCHEMA_FIXTURE"):
        FIXTURE.write_text(text, encoding="utf-8", newline="\n")

    assert json.loads(FIXTURE.read_text(encoding="utf-8")) == current
