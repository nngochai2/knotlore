"""The shared node label (ADR-0050): never reported as a type, and answers
are the same on a graph ingestion hasn't upgraded."""

from __future__ import annotations

from typing import Any

import pytest
from neo4j import Driver

from knowledge_mcp.graph import GraphReader

from .conftest import call, write

pytestmark = pytest.mark.neo4j

LABEL = "_Knotlore"


async def _answers(graph: GraphReader, seed: dict[str, Any]) -> list[dict[str, Any]]:
    commit = next(n["properties"]["id"] for n in seed["nodes"] if "COMMIT" in n["labels"])
    path = next(n["properties"]["path"] for n in seed["nodes"] if "SOURCE_FILE" in n["labels"])
    return [
        await call(graph, "find", query="round"),
        await call(graph, "get_node", id=commit),
        await call(graph, "trace_file", path=path),
        await call(graph, "graph_overview"),
    ]


async def test_the_label_is_never_reported(graph: GraphReader, seed: dict[str, Any]) -> None:
    assert LABEL not in str(await _answers(graph, seed))


@pytest.mark.parametrize("which", ["all", "some"])
async def test_a_graph_not_wholly_upgraded_gives_the_same_answers(
    graph: GraphReader, neo4j_driver: Driver, seed: dict[str, Any], which: str
) -> None:
    upgraded = await _answers(graph, seed)
    where = "" if which == "all" else "WHERE n:SOURCE_FILE "
    write(neo4j_driver, f"MATCH (n:{LABEL}) {where}REMOVE n:{LABEL}")

    assert await _answers(graph, seed) == upgraded


async def test_a_node_written_before_its_document_has_no_type(graph: GraphReader, neo4j_driver: Driver) -> None:
    write(neo4j_driver, f"CREATE (:{LABEL} {{id: 'later'}})")

    node = (await call(graph, "get_node", id="later"))["node"]

    assert (node["type"], node["labels"]) == (None, [])
