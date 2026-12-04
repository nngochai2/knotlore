"""Structural rules and settings; no Neo4j needed.

- The server never imports backend or pipeline code (ADR-0028, #32).
- `graph.py` is the only module that imports the driver (spec §6.5).
- It binds to localhost unless told otherwise (ADR-0032).
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from knowledge_mcp.kg import kg_schema
from knowledge_mcp.settings import Settings, SettingsError

PACKAGE = Path(__file__).resolve().parents[1] / "knowledge_mcp"


def _imported_roots(path: Path) -> set[str]:
    roots: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            roots.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            roots.add(node.module.split(".")[0])
    return roots


def test_no_module_imports_backend_code() -> None:
    for path in PACKAGE.rglob("*.py"):
        assert not _imported_roots(path) & {"app", "backend", "cli"}, path


def test_only_the_graph_module_imports_the_driver() -> None:
    importers = {p.name for p in PACKAGE.rglob("*.py") if "neo4j" in _imported_roots(p)}
    assert importers == {"graph.py"}


def test_kg_schema_loads_from_the_repo() -> None:
    schema = kg_schema()
    assert "ISSUE" in schema.ENTITY_TYPES
    assert schema.SCHEMA_VERSION


def test_settings_default_to_localhost() -> None:
    settings = Settings.from_env({})
    assert (settings.bind, settings.port) == ("127.0.0.1", 8765)
    assert settings.neo4j_uri == "bolt://localhost:7687"


def test_settings_read_the_environment() -> None:
    settings = Settings.from_env(
        {
            "KNOTLORE_BIND": "0.0.0.0",
            "KNOTLORE_MCP_PORT": "9000",
            "NEO4J_URI": "bolt://db:7687",
            "NEO4J_USER": "reader",
            "NEO4J_PASSWORD": "s3cret",
        }
    )
    assert (settings.bind, settings.port) == ("0.0.0.0", 9000)
    assert (settings.neo4j_uri, settings.neo4j_user, settings.neo4j_password) == ("bolt://db:7687", "reader", "s3cret")


@pytest.mark.parametrize("port", ["", "abc", "0", "70000"])
def test_a_bad_port_is_a_clear_error(port: str) -> None:
    with pytest.raises(SettingsError, match="KNOTLORE_MCP_PORT"):
        Settings.from_env({"KNOTLORE_MCP_PORT": port})


def test_the_password_is_not_in_the_settings_repr() -> None:
    assert "s3cret" not in repr(Settings.from_env({"NEO4J_PASSWORD": "s3cret"}))
