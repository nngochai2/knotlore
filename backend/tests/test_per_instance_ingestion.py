"""Hash bookkeeping is per Instance (#94, ADR-0025): one Instance's run never
removes another's documents, run through the real `JobRunner`, Obsidian
adapter and Neo4j sink."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from app.db.neo4j_client import get_driver
from app.jobs.runner import JobRunner
from app.jobs.store import connect, now_iso

pytestmark = [pytest.mark.neo4j, pytest.mark.usefixtures("live_neo4j")]

CONFIG = str(Path(__file__).resolve().parent / "fixtures" / "obsidian_config.yml")


def _vault(root: Path, notes: dict[str, str]) -> str:
    (root / "Project").mkdir(parents=True, exist_ok=True)
    for name, body in notes.items():
        (root / "Project" / name).write_text(body, encoding="utf-8")
    return str(root)


def _run(runner: JobRunner, instance_id: str, path: str) -> list[str]:
    if runner.instances.get_instance(instance_id) is None:
        runner.instances.create_instance(instance_id, instance_id, "obsidian", path, ["neo4j"], now_iso())

    async def main() -> str:
        job_id = await runner.start(instance_id, "obsidian", path, ["neo4j"], "cfg", CONFIG)
        await asyncio.gather(*runner._tasks.values())
        return job_id

    row = runner.store.get_job(asyncio.run(main()))
    assert row is not None and row.result is not None, row
    return sorted(s.outcome for s in row.result.doc_statuses)


def _names() -> set[str]:
    with get_driver().session() as session:
        return {r["n"] for r in session.run("MATCH (n) WHERE n.source_doc IS NOT NULL RETURN n.name AS n")}


def _links() -> set[tuple[str, str]]:
    with get_driver().session() as session:
        rows = session.run("MATCH (a)-[r]->(b) RETURN a.name AS a, b.name AS b")
        return {(r["a"], r["b"]) for r in rows}


def test_a_second_instance_leaves_the_first_ones_graph_data_intact(tmp_path):
    runner = JobRunner(connect(":memory:"))
    first = _vault(tmp_path / "first", {"Alpha.md": "a"})
    second = _vault(tmp_path / "second", {"Beta.md": "b"})

    _run(runner, "one", first)
    outcomes = _run(runner, "two", second)

    assert outcomes == ["updated"]
    assert _names() == {"Alpha", "Beta"}


def test_a_removed_document_is_cleaned_up_only_for_its_own_instance(tmp_path):
    runner = JobRunner(connect(":memory:"))
    first = _vault(tmp_path / "first", {"Alpha.md": "a", "Gone.md": "g"})
    second = _vault(tmp_path / "second", {"Beta.md": "b"})
    _run(runner, "one", first)
    _run(runner, "two", second)

    (tmp_path / "first" / "Project" / "Gone.md").unlink()
    outcomes = _run(runner, "one", first)

    assert outcomes == ["removed", "skipped"]
    assert _names() == {"Alpha", "Beta"}


def test_re_ingesting_everything_keeps_the_links_between_documents(tmp_path):
    # What an upgraded database does once: every document is unrecorded, so
    # each is cleaned up before its write, over a graph that already has it.
    # A.md is written before B.md, whose cleanup must not take A's link.
    path = _vault(tmp_path / "v", {"A.md": "See [[B]].", "B.md": "See [[A]]."})
    conn = connect(":memory:")
    runner = JobRunner(conn)
    _run(runner, "one", path)
    before = _links()
    assert len(before) == 2

    conn.execute("DELETE FROM doc_hashes")
    _run(runner, "one", path)

    assert _links() == before


def test_a_changed_document_keeps_incoming_links_and_drops_stale_properties(tmp_path):
    path = _vault(tmp_path / "v", {"A.md": "See [[B]].", "B.md": "b"})
    runner = JobRunner(connect(":memory:"))
    _run(runner, "one", path)
    with get_driver().session() as session:
        session.run("MATCH (n {name: 'B'}) SET n.stale = 'left over'").consume()
    before = _links()

    (tmp_path / "v" / "Project" / "B.md").write_text("changed", encoding="utf-8")
    _run(runner, "one", path)

    assert _links() == before
    with get_driver().session() as session:
        row = session.run("MATCH (n {name: 'B'}) RETURN n.stale AS stale").single()
    assert row is not None and row["stale"] is None
