"""Shared test setup: a real Neo4j loaded with the seed graph (ADR-0038).

`seed_graph.json` is produced by the backend's `test_seed_graph.py` from the
synthetic sample project through the real sink, and `git_seed_graph.json`
from a synthetic Git repository by the same test. They're loaded here with
generic Cypher, so these tests never import backend code.
"""

from __future__ import annotations

import json
import os
from collections import defaultdict
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from mcp.shared.memory import create_connected_server_and_client_session
from neo4j import Driver, GraphDatabase

from knowledge_mcp.graph import GraphReader
from knowledge_mcp.kg import kg_schema
from knowledge_mcp.server import build_server
from knowledge_mcp.settings import Settings

SEED_PATH = Path(__file__).resolve().parent / "seed_graph.json"
GIT_SEED_PATH = SEED_PATH.with_name("git_seed_graph.json")
PROJECT = "https://ado.example.test/DefaultCollection/Sample"


def _label(name: str) -> str:
    # Labels and types come from the committed seed, but they're still
    # spliced into Cypher, so only kg-schema's vocabulary is accepted.
    allowed = {
        *kg_schema().ENTITY_TYPES,
        *kg_schema().RELATIONSHIP_TYPES,
        kg_schema().NODE_LABEL,
    }
    if name not in allowed:
        raise ValueError(f"not a kg-schema type: {name!r}")
    return name


def load_seed(driver: Driver, *seeds: dict[str, Any]) -> None:
    """Replace the graph with these snapshots. Nodes they share (source files
    under one code root) are made once."""
    with driver.session() as session:
        session.run("MATCH (n) DETACH DELETE n").consume()
    for seed in seeds:
        _add_seed(driver, seed)


def _add_seed(driver: Driver, seed: dict[str, Any]) -> None:
    with driver.session() as session:
        by_labels: dict[tuple[str, ...], list[dict[str, Any]]] = defaultdict(list)
        for node in seed["nodes"]:
            by_labels[tuple(node["labels"])].append(node["properties"])
        for labels, rows in by_labels.items():
            label_clause = "".join(f":{_label(label)}" for label in labels)
            session.run(f"UNWIND $rows AS row MERGE (n{label_clause} {{id: row.id}}) ON CREATE SET n = row", rows=rows).consume()
        by_type: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for rel in seed["relationships"]:
            by_type[rel["type"]].append(rel)
        for rel_type, rels in by_type.items():
            session.run(
                "UNWIND $rows AS row "
                "MATCH (a {id: row.from}), (b {id: row.to}) "
                f"CREATE (a)-[r:{_label(rel_type)}]->(b) SET r = row.properties",
                rows=rels,
            ).consume()


@pytest.fixture(scope="session")
def neo4j_driver() -> Iterator[Driver]:
    uri = os.environ.get("NEO4J_TEST_URI")
    if not uri:
        if os.environ.get("CI"):
            pytest.fail("NEO4J_TEST_URI is not set; CI must run the live Neo4j tests")
        pytest.skip("NEO4J_TEST_URI is not set (start a throwaway Neo4j to run this)")
    auth = (os.environ.get("NEO4J_TEST_USER", "neo4j"), os.environ.get("NEO4J_TEST_PASSWORD", "password"))
    driver = GraphDatabase.driver(uri, auth=auth)
    try:
        yield driver
    finally:
        driver.close()


@pytest.fixture(scope="session")
def seed() -> dict[str, Any]:
    data: dict[str, Any] = json.loads(SEED_PATH.read_text(encoding="utf-8"))
    return data


@pytest.fixture(scope="session")
def git_seed() -> dict[str, Any]:
    data: dict[str, Any] = json.loads(GIT_SEED_PATH.read_text(encoding="utf-8"))
    return data


@pytest.fixture
def graph(neo4j_driver: Driver, seed: dict[str, Any]) -> GraphReader:
    """The seed graph, reloaded per test so a test that adds a node can't
    leak it into the next one."""
    load_seed(neo4j_driver, seed)
    return GraphReader(neo4j_driver)


@pytest.fixture
def git_graph(neo4j_driver: Driver, seed: dict[str, Any], git_seed: dict[str, Any]) -> GraphReader:
    """The sample project and the Git repository."""
    load_seed(neo4j_driver, seed, git_seed)
    return GraphReader(neo4j_driver)


@pytest.fixture
def git_only(neo4j_driver: Driver, git_seed: dict[str, Any]) -> GraphReader:
    """The Git repository alone: no issues, no spec."""
    load_seed(neo4j_driver, git_seed)
    return GraphReader(neo4j_driver)


def write(driver: Driver, cypher: str, **params: Any) -> None:
    with driver.session() as session:
        session.run(cypher, **params).consume()


async def call(graph: GraphReader, tool: str, **arguments: Any) -> dict[str, Any]:
    """Call one tool through a real MCP client session (in memory)."""
    server = build_server(graph, Settings())
    async with create_connected_server_and_client_session(server) as client:
        result = await client.call_tool(tool, arguments)
    assert not result.isError, result.content
    assert result.structuredContent is not None
    return result.structuredContent
