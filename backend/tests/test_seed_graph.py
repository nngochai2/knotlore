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

A second snapshot, `git_seed_graph.json`, holds Git commits (ADR-0048): the
billing repository of `fixtures/git_repo.py` with a few more commits for the
cases the server has to join, read by one source, and its newest commits
again by a second source on a clone. Its code root is the sample's, so the
two snapshots share `SOURCE_FILE` nodes. Same flag to regenerate.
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
from app.pipeline.sources.git.adapter import GitSourceAdapter
from app.pipeline.sources.git.config import git_config_from_dict
from app.pipeline.types import JobResult
from app.sample import DEFAULT_SAMPLE_ROOT, SAMPLE_SOURCES
from fixtures.git_repo import GitRepo, billing_repository

pytestmark = [pytest.mark.neo4j, pytest.mark.usefixtures("live_neo4j")]

SEED_PATH = Path(__file__).resolve().parents[2] / "knowledge-mcp" / "tests" / "seed_graph.json"
GIT_SEED_PATH = SEED_PATH.with_name("git_seed_graph.json")

GIT_CONFIG: dict[str, Any] = {
    "name": "Billing repository",
    "code_roots": [{"name": "billing"}],
    "issue_keys": [
        {"pattern": r"\b(?:ABC|OPS)-\d+\b"},
        {"pattern": r"\bAB#\d+\b"},
        {"pattern": r"(?<![\w#])#\d+\b"},
    ],
    "requirement_id": {"pattern": r"\bBR[-\s]?(\d+)\b", "flags": "IGNORECASE", "format": "BR{:02d}"},
}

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


def _assert_snapshot(path: Path) -> None:
    actual = dump_graph()

    if os.environ.get("REGEN_SEED_GRAPH"):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(actual, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")

    assert path.exists(), f"{path} is missing; run with REGEN_SEED_GRAPH=1"
    expected = json.loads(path.read_text(encoding="utf-8"))
    assert actual == expected, f"{path.name} changed; rerun with REGEN_SEED_GRAPH=1 and review the diff"


def test_the_seed_graph_snapshot_matches_what_the_sink_writes() -> None:
    _ingest_sample_project()
    _assert_snapshot(SEED_PATH)


def _source_file(name: str) -> str:
    return f"// {name}\n" + "".join(f"// {name} line {n}\n" for n in range(20))


def _git_repository(folder: Path) -> GitRepo:
    repo, _ = billing_repository(folder)
    # A key in both the message and the branch, a requirement only the branch
    # names, and a plain `#123`.
    repo.branch("feature/ABC-3-BR-2")
    repo.commit("ABC-3: round half up\n\nCloses #123", {"src/Billing/Rounding.cs": _source_file("HalfUp")})
    repo.checkout("main")
    repo.merge("feature/ABC-3-BR-2")
    # A work item that only the branch names.
    repo.branch("bugfix/AB#102-rounding")
    repo.commit("Fix the rounding of credit notes", {"src/Billing/CreditNote.cs": _source_file("CreditNote")})
    repo.checkout("main")
    repo.merge("bugfix/AB#102-rounding")
    repo.commit("AB#101 show the tax rate", {"src/Billing/Invoice.cs": _source_file("Rate")})
    repo.commit("AB#123: print totals", {"src/Billing/Invoice.cs": _source_file("Totals")})
    # The later of these two has the earlier local time.
    repo.commit("Add the tax table", {"src/Billing/Tax.cs": _source_file("Table")}, at=40, offset="+0900")
    repo.commit("Correct the tax table", {"src/Billing/Tax.cs": _source_file("Fixed")}, at=41, offset="-0900")
    return repo


def _ingest_git(source_path: Path, source_key: str, **settings: Any) -> None:
    config = git_config_from_dict({**GIT_CONFIG, **settings})
    adapter = GitSourceAdapter(config)
    # An Instance's key is random; a snapshot needs the same ids every time.
    adapter.source_key = source_key
    result = Pipeline().run(adapter, str(source_path), [Neo4jSink()], config, lambda doc_id, fraction: None)
    failed = [s for s in result.doc_statuses if s.outcome == "failed"]
    assert not failed, failed


def test_the_git_seed_graph_snapshot_matches_what_the_sink_writes(tmp_path: Path) -> None:
    repo = _git_repository(tmp_path / "billing")
    clone = tmp_path / "clone"
    GitRepo(tmp_path / "runner").git("clone", "--quiet", repo.folder.as_uri(), str(clone))

    _ingest_git(repo.folder, "billing")
    _ingest_git(clone, "billing-clone", max_commits=3)

    _assert_snapshot(GIT_SEED_PATH)
