"""The knowledge MCP's seed graph (ADR-0038): the synthetic sample project
ingested through the real pipeline and `Neo4jSink`, dumped, and compared
with the snapshot the MCP server's tests load (`knowledge-mcp/tests/
seed_graph.json`).

This snapshot is the contract between what the sink writes and what the
server reads. A sink change that alters it fails here first; rerun with
`REGEN_SEED_GRAPH=1` to rewrite the snapshot, then run the MCP tests
against the new shape.

The sample is the Azure DevOps fixture project, the vault, and one spec
document named after work item 101's attachment ("Billing spec.docx", a
copy of the docx table fixture), so the attachment filename join has
something to match.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest

from app.db.neo4j_client import get_driver
from app.pipeline.core import Pipeline
from app.pipeline.registry import SOURCES
from app.pipeline.sinks.neo4j import Neo4jSink
from app.pipeline.types import JobResult
from app.sample import DEFAULT_SAMPLE_ROOT, SAMPLE_SOURCES

pytestmark = [pytest.mark.neo4j, pytest.mark.usefixtures("live_neo4j")]

SEED_PATH = Path(__file__).resolve().parents[2] / "knowledge-mcp" / "tests" / "seed_graph.json"

# Timestamps differ on every run; everything else the sink writes is a
# function of the fixtures (ids are content hashes).
_VOLATILE = {"created_at", "updated_at"}


def _ingest_sample_project() -> list[JobResult]:
    """The same `SAMPLE_SOURCES` the quickstart seeds (ADR-0040)."""
    sink = Neo4jSink()
    results = []
    for source in SAMPLE_SOURCES:
        adapter_cls, load_config = SOURCES[source.source_type]
        config = load_config(str(source.config_path(DEFAULT_SAMPLE_ROOT)))
        results.append(
            Pipeline().run(
                adapter_cls(config),
                source.source_path(DEFAULT_SAMPLE_ROOT),
                [sink],
                config,
                progress=lambda doc_id, fraction: None,
            )
        )
    return results


def _clean(props: dict[str, Any]) -> dict[str, Any]:
    return {k: props[k] for k in sorted(props) if k not in _VOLATILE}


def dump_graph() -> dict[str, Any]:
    with get_driver().session() as session:
        nodes = [
            {"id": r["id"], "labels": sorted(r["labels"]), "properties": _clean(dict(r["props"]))}
            for r in session.run("MATCH (n) RETURN n.id AS id, labels(n) AS labels, properties(n) AS props")
        ]
        relationships = [
            {"from": r["src"], "type": r["type"], "to": r["dst"], "properties": _clean(dict(r["props"]))}
            for r in session.run(
                "MATCH (a)-[r]->(b) RETURN a.id AS src, type(r) AS type, b.id AS dst, properties(r) AS props"
            )
        ]
    nodes.sort(key=lambda n: n["id"])
    relationships.sort(key=lambda r: (r["from"], r["type"], r["to"]))
    return {"nodes": nodes, "relationships": relationships}


def test_the_sample_project_ingests_cleanly() -> None:
    for result in _ingest_sample_project():
        failed = [s for s in result.doc_statuses if s.outcome == "failed"]
        assert not failed, failed


def test_the_seed_graph_snapshot_matches_what_the_sink_writes() -> None:
    _ingest_sample_project()
    actual = dump_graph()

    if os.environ.get("REGEN_SEED_GRAPH"):
        SEED_PATH.parent.mkdir(parents=True, exist_ok=True)
        SEED_PATH.write_text(json.dumps(actual, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")

    assert SEED_PATH.exists(), f"{SEED_PATH} is missing; run with REGEN_SEED_GRAPH=1"
    expected = json.loads(SEED_PATH.read_text(encoding="utf-8"))
    assert actual == expected, "the seed graph changed; rerun with REGEN_SEED_GRAPH=1 and review the diff"
