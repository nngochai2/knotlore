"""`cli.py split-ids` moves one of two colliding Instances to ids of its own,
in place (ADR-0044). Real adapters, pipeline, operational store and Neo4j."""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path
from typing import Any

import pytest
from docx import Document

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

import cli
from app.db.neo4j_client import close_driver, get_driver
from app.jobs.store import CorrectionStore, HashStore, InstanceStore, JobStore, SourceKeyStore, connect, now_iso
from app.pipeline.core import Pipeline
from app.pipeline.registry import SOURCES
from app.pipeline.sinks.dryrun import DryRunSink
from app.pipeline.sinks.neo4j import Neo4jSink
from app.pipeline.source_keys import SplitPendingError
from app.pipeline.types import DocStatus, JobResult

pytestmark = [pytest.mark.neo4j, pytest.mark.usefixtures("live_neo4j")]

FIXTURES = Path(__file__).resolve().parent / "fixtures"
CONFIGS = {"obsidian": "obsidian_config.yml", "docx": "br_requirements.yml"}


def _query(cypher: str, **params: Any) -> list[dict[str, Any]]:
    with get_driver().session() as session:
        return [dict(row) for row in session.run(cypher, **params)]


def _graph() -> tuple[list[tuple[Any, ...]], list[tuple[Any, ...]]]:
    """Everything but timestamps."""
    nodes = _query("MATCH (n) RETURN n.id AS id, n.name AS name, n.source_doc AS doc, n.content_hash AS hash")
    edges = _query(
        "MATCH (a)-[r]->(b) RETURN a.id AS a, type(r) AS t, b.id AS b, r.origin AS origin, "
        "r.source_doc AS doc, r.orphaned AS orphaned"
    )
    return (
        sorted(tuple(map(str, row.values())) for row in nodes),
        sorted(tuple(map(str, row.values())) for row in edges),
    )


class _App:
    def __init__(self, tmp_path: Path) -> None:
        self.tmp_path = tmp_path
        self.db = str(tmp_path / "db.sqlite3")
        self.conn = connect(self.db)
        self.instances = InstanceStore(self.conn)
        self.hashes = HashStore(self.conn)
        self.keys = SourceKeyStore(self.conn)
        self.corrections = CorrectionStore(self.conn)

    def add(
        self, instance_id: str, notes: dict[str, str], *, folder_name: str | None = None, sink: str = "neo4j"
    ) -> None:
        folder = self.tmp_path / (folder_name or instance_id)
        for name, body in notes.items():
            path = folder / "Project" / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(body, encoding="utf-8")
        self.instances.create_instance(instance_id, instance_id, "obsidian", str(folder), [sink], now_iso())

    def run(self, instance_id: str, *, keyed: bool = True) -> list[str]:
        instance = self.instances.get_instance(instance_id)
        assert instance is not None
        factory, load_config = SOURCES[instance.source_type]
        config = load_config(str(FIXTURES / CONFIGS[instance.source_type]))
        result = Pipeline().run(
            factory(config),
            instance.source_path,
            [DryRunSink() if instance.sinks == ["dryrun"] else Neo4jSink()],
            config,
            lambda doc_id, fraction: None,
            store=self.hashes,
            instance_id=instance_id,
            tombstones=self.corrections.tombstoned_edges,
            keys=self.keys if keyed else None,
        )
        assert not [s for s in result.doc_statuses if s.outcome == "failed"], result.doc_statuses
        return sorted(s.outcome for s in result.doc_statuses)

    def ran_before_keys(self, instance_id: str) -> None:
        """Ingested by an earlier version, then upgraded."""
        self.run(instance_id, keyed=False)
        instance = self.instances.get_instance(instance_id)
        assert instance is not None
        self.keys.assign(instance_id, instance.source_type, instance.source_path, "")

    def split(self, *args: str) -> int:
        return cli.run_split_ids(cli.parse_args(["split-ids", "--db", self.db, *args]))

    def node(self, instance_id: str, name: str) -> str:
        """The id of the node this Instance's note is, going by its records."""
        ids = self.hashes.doc_ids_for_instance(instance_id)
        return next(
            r["id"]
            for r in _query("MATCH (n {name: $name}) RETURN n.id AS id", name=name)
            if r["id"] in ids
        )


def _colliding(tmp_path: Path) -> _App:
    """Two vaults that both have `Project/Shared.md`, ingested before keys.
    A person deleted two's link to it and drew two curated ones."""
    app = _App(tmp_path)
    app.add("one", {"A.md": "See [[Shared]].", "Shared.md": "one's"})
    app.add("two", {"C.md": "See [[Shared]] and [[D]].", "D.md": "d", "Shared.md": "two's"})
    app.ran_before_keys("one")
    app.ran_before_keys("two")
    c, d, shared = app.node("two", "C"), app.node("two", "D"), app.node("two", "Shared")
    app.corrections.log("delete", "LINKS_TO", c, shared, None, now_iso())
    _query("MATCH ({id: $c})-[r:LINKS_TO]->({id: $s}) DELETE r", c=c, s=shared)
    curate = "MATCH (a {id: $a}), (b {id: $b}) CREATE (a)-[:IMPLEMENTS {origin: 'curated'}]->(b)"
    _query(curate, a=c, b=d)
    _query(curate, a=d, b=shared)
    return app


def _edges(app: _App) -> set[tuple[str, str, str]]:
    """(from, type, to) by "instance/name"."""
    names = {}
    for instance_id in ("one", "two"):
        ids = app.hashes.doc_ids_for_instance(instance_id)
        for row in _query("MATCH (n) RETURN n.id AS id, n.name AS name"):
            if row["id"] in ids:
                names.setdefault(row["id"], f"{instance_id}/{row['name']}")
    rows = _query("MATCH (a)-[r]->(b) RETURN a.id AS a, type(r) AS t, b.id AS b")
    return {(names[r["a"]], r["t"], names[r["b"]]) for r in rows}


def test_without_apply_it_only_reports(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    app = _colliding(tmp_path)
    before = (_graph(), "\n".join(app.conn.iterdump()))

    assert app.split() == 0
    listed = capsys.readouterr().out
    assert app.split("--instance", "two") == 0
    planned = capsys.readouterr().out

    assert (_graph(), "\n".join(app.conn.iterdump())) == before
    assert "one" in listed and "two" in listed and "1 shared" in listed
    assert "2 documents renamed" in planned and "1 shared" in planned
    assert "D -IMPLEMENTS-> Shared" in planned
    assert "--apply" in planned


def test_apply_separates_them_and_keeps_what_a_person_did(tmp_path: Path) -> None:
    app = _colliding(tmp_path)
    renamed = app.node("two", "C")

    assert app.split("--instance", "two", "--apply") == 0

    assert app.keys.key("two") and app.keys.key("one") == ""
    assert app.node("two", "C") != renamed
    assert app.run("one") == ["updated", "updated"]
    assert app.run("two") == ["updated", "updated", "updated"]
    edges = _edges(app)
    assert ("one/A", "LINKS_TO", "one/Shared") in edges
    assert ("two/C", "LINKS_TO", "two/D") in edges
    # The curated link between two's own notes followed them.
    assert ("two/C", "IMPLEMENTS", "two/D") in edges
    # The one on the shared node stayed with the folder that kept it.
    assert ("two/D", "IMPLEMENTS", "one/Shared") in edges
    # The deleted link stays deleted against two's new copy.
    assert ("two/C", "LINKS_TO", "two/Shared") not in edges
    assert ("two/C", "LINKS_TO", "one/Shared") not in edges
    assert app.node("one", "Shared") != app.node("two", "Shared")
    assert len(_query("MATCH (n) RETURN n")) == 5
    # Settled: nothing left to do or to rewrite.
    assert app.run("one") == ["skipped", "skipped"]
    assert app.run("two") == ["skipped", "skipped", "skipped"]


def _end_state(app: _App) -> tuple[Any, ...]:
    app.run("one")
    app.run("two")
    corrections = app.conn.execute(
        "SELECT action, rel_type, from_node_id, to_node_id FROM corrections ORDER BY id"
    ).fetchall()
    return (_graph(), corrections, app.keys.key("two"))


@pytest.mark.parametrize("fails", ["rename_ids", "finish_split"])
def test_it_can_be_run_again_after_a_failure(tmp_path: Path, fails: str) -> None:
    reference = _colliding(tmp_path)
    reference.split("--instance", "two", "--apply")
    expected = _end_state(reference)

    # The same again from nothing, failing part way.
    _query("MATCH (n) DETACH DELETE n")
    reference.conn.close()
    shutil.rmtree(tmp_path)
    tmp_path.mkdir()
    app = _colliding(tmp_path)
    owner = Neo4jSink if fails == "rename_ids" else SourceKeyStore
    original = getattr(owner, fails)

    def fail(self: Any, *args: Any) -> None:
        if fails == "rename_ids":
            # Some renamed, then the graph goes away.
            node_ids, doc_ids = args
            original(self, dict(list(node_ids.items())[:1]), {})
        raise RuntimeError("stopped half way")

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(owner, fails, fail)
        with pytest.raises(RuntimeError):
            app.split("--instance", "two", "--apply")

    # Neither side may be ingested into a half-renamed graph.
    with pytest.raises(SplitPendingError, match="split-ids"):
        app.run("two")

    assert app.split("--instance", "two", "--apply") == 0
    assert _end_state(app) == expected


def test_it_refuses_while_a_job_is_recorded_as_running(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    app = _colliding(tmp_path)
    JobStore(app.conn).create_job("j", "one", "obsidian", "/a", ["neo4j"], "cfg", now_iso())
    before = _graph()

    assert app.split("--instance", "two", "--apply") == 1

    assert "running" in capsys.readouterr().err
    assert _graph() == before


def test_there_is_nothing_to_split_between_instances_that_share_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    app = _App(tmp_path)
    app.add("one", {"A.md": "a"})
    app.add("two", {"B.md": "b"})
    app.ran_before_keys("one")
    app.ran_before_keys("two")

    assert app.split() == 0
    assert app.split("--instance", "two", "--apply") == 1

    captured = capsys.readouterr()
    assert "No documents are shared" in captured.out
    assert "nothing to split" in captured.err
    assert app.keys.key("two") == ""


def test_docx_requirements_keep_their_curated_links(tmp_path: Path) -> None:
    app = _App(tmp_path)
    spec = next((FIXTURES / "sample_specs").rglob("*.docx"))
    for name, files in {"one": ["shared.docx"], "two": ["shared.docx", "own.docx"]}.items():
        (tmp_path / name).mkdir()
        for file in files:
            shutil.copy(spec, tmp_path / name / file)
        app.instances.create_instance(name, name, "docx", str(tmp_path / name), ["neo4j"], now_iso())
        app.ran_before_keys(name)
    own = next(d for d in app.hashes.doc_ids_for_instance("two") - app.hashes.doc_ids_for_instance("one"))
    a, b = [r["id"] for r in _query("MATCH (n {source_doc: $d}) RETURN n.id AS id ORDER BY id", d=own)][:2]
    _query("MATCH (a {id: $a}), (b {id: $b}) CREATE (a)-[:IMPLEMENTS {origin: 'curated'}]->(b)", a=a, b=b)

    assert app.split("--instance", "two", "--apply") == 0
    app.run("one")
    app.run("two")

    curated = _query(
        "MATCH (a)-[r {origin: 'curated'}]->(b) RETURN a.source_doc AS a, b.source_doc AS b, r.orphaned AS o"
    )
    mine = app.hashes.doc_ids_for_instance("two")
    assert len(curated) == 1 and curated[0]["o"] is None
    assert curated[0]["a"] == curated[0]["b"] and curated[0]["a"] in mine
    assert not mine & app.hashes.doc_ids_for_instance("one")
    per_document = len(_query("MATCH (n {source_doc: $d}) RETURN n", d=curated[0]["a"]))
    assert len(_query("MATCH (n) RETURN n")) == 3 * per_document


# ── the graph must be the one the records describe ──────────────────────


def _records(app: _App) -> str:
    return "\n".join(app.conn.iterdump())


def _forget_graph(app: _App, *names: str) -> None:
    """Removes the nodes of two's own notes, as if NEO4J_URI named a graph
    that doesn't hold them."""
    ids = [app.node("two", name) for name in names]
    _query("MATCH (n) WHERE n.id IN $ids DETACH DELETE n", ids=ids)


def test_the_report_names_the_graph(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    app = _colliding(tmp_path)

    assert app.split("--instance", "two") == 0

    assert os.environ["NEO4J_URI"] in capsys.readouterr().out


@pytest.mark.parametrize("graph", ["empty", "only the other folder"])
def test_it_refuses_a_graph_without_the_instances_documents(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], graph: str
) -> None:
    app = _colliding(tmp_path)
    if graph == "empty":
        _query("MATCH (n) DETACH DELETE n")
    else:
        _forget_graph(app, "C", "D")
    before = _records(app)

    assert app.split("--instance", "two", "--apply") == 1

    error = capsys.readouterr().err
    assert os.environ["NEO4J_URI"] in error and "NEO4J_URI" in error
    assert _records(app) == before


def test_documents_without_a_node_are_reported_not_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    app = _colliding(tmp_path)
    _forget_graph(app, "C")

    assert app.split("--instance", "two", "--apply") == 0

    assert "1 of its documents has no node in the graph" in capsys.readouterr().out


@pytest.mark.parametrize("fails", ["rename_ids", "finish_split"])
def test_it_will_not_finish_against_another_graph(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], fails: str
) -> None:
    app = _colliding(tmp_path)
    owner = Neo4jSink if fails == "rename_ids" else SourceKeyStore

    def fail(self: Any, *args: Any) -> None:
        raise RuntimeError("stopped")

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(owner, fails, fail)
        with pytest.raises(RuntimeError):
            app.split("--instance", "two", "--apply")
    _query("MATCH (n) DETACH DELETE n")
    before = _records(app)

    assert app.split("--apply") == 1

    assert os.environ["NEO4J_URI"] in capsys.readouterr().err
    assert _records(app) == before
    assert app.keys.pending_split() is not None


def test_an_unreachable_graph_is_named(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    app = _colliding(tmp_path)
    before = _records(app)
    monkeypatch.setenv("NEO4J_URI", "bolt://127.0.0.1:1")
    close_driver()

    try:
        assert app.split("--instance", "two", "--apply") == 1
    finally:
        close_driver()

    error = capsys.readouterr().err
    assert "Couldn't reach the graph at bolt://127.0.0.1:1" in error
    assert _records(app) == before


# ── dry runs have nothing in the graph ──────────────────────────────────


def test_a_dry_run_of_the_same_folder_is_left_alone(tmp_path: Path) -> None:
    app = _colliding(tmp_path)
    app.add("dry", {}, folder_name="two", sink="dryrun")
    app.run("dry")
    key, ids = app.keys.key("dry"), app.hashes.doc_ids_for_instance("dry")

    assert app.split("--instance", "two", "--apply") == 0

    assert app.keys.key("dry") == key and app.hashes.doc_ids_for_instance("dry") == ids
    assert app.run("dry") == ["skipped", "skipped", "skipped"]


def test_a_dry_run_is_no_collision(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    app = _App(tmp_path)
    app.add("one", {"A.md": "a"})
    app.add("dry", {"A.md": "a"}, sink="dryrun")
    app.ran_before_keys("one")
    app.ran_before_keys("dry")

    assert app.split() == 0
    assert "No documents are shared" in capsys.readouterr().out
    assert app.split("--instance", "dry", "--apply") == 1
    assert "nothing to split" in capsys.readouterr().err


# ── documents the records don't show ────────────────────────────────────


def _job(app: _App, instance_id: str, status: str = "completed", *statuses: DocStatus) -> None:
    """A job the server recorded for the Instance."""
    jobs = JobStore(app.conn)
    job_id = f"{instance_id}-{len(jobs.list_jobs()[0])}"
    jobs.create_job(job_id, instance_id, "obsidian", "/", ["neo4j"], "cfg", now_iso())
    jobs.complete_job(job_id, status, JobResult(doc_statuses=list(statuses)), now_iso())  # type: ignore[arg-type]


def test_a_deleted_link_stays_deleted_when_its_target_has_no_node(tmp_path: Path) -> None:
    app = _App(tmp_path)
    app.add("one", {"Shared.md": "one's", "Other.md": "one's"})
    app.add("two", {"C.md": "See [[Shared]].", "Shared.md": "two's", "Other.md": "two's"})
    app.ran_before_keys("one")
    app.ran_before_keys("two")
    c, shared = app.node("two", "C"), app.node("two", "Shared")
    app.corrections.log("delete", "LINKS_TO", c, shared, None, now_iso())
    _query("MATCH ({id: $c})-[r]->({id: $s}) DELETE r", c=c, s=shared)
    # One drops its copy, which deletes the node two still has a file for (#105).
    (tmp_path / "one/Project/Shared.md").unlink()
    app.run("one")

    assert app.split("--instance", "two", "--apply") == 0
    app.run("one")
    app.run("two")

    assert _query("MATCH ({name: 'C'})-[r]->({name: 'Shared'}) RETURN r") == []


@pytest.mark.parametrize("why", ["rows dropped by an upgrade", "cancelled", "failed document"])
def test_it_refuses_while_a_folders_records_are_incomplete(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], why: str
) -> None:
    app = _colliding(tmp_path)
    if why == "rows dropped by an upgrade":
        _job(app, "one", "completed", DocStatus("x", "updated"))
        app.conn.execute("DELETE FROM doc_hashes WHERE instance_id = 'one'")
        app.conn.commit()
    elif why == "cancelled":
        _job(app, "one", "cancelled", DocStatus("x", "updated"))
    else:
        _job(app, "one", "completed", DocStatus("never-recorded", "failed", "boom"))
    before = (_graph(), _records(app))

    assert app.split("--instance", "two", "--apply") == 1

    error = capsys.readouterr().err
    assert "one" in error and "to completion" in error
    assert (_graph(), _records(app)) == before


@pytest.mark.parametrize("why", ["failed but recorded", "everything removed", "empty"])
def test_runs_that_left_complete_records_do_not_block(tmp_path: Path, why: str) -> None:
    app = _colliding(tmp_path)
    app.add("three", {})
    if why == "failed but recorded":
        recorded = next(iter(app.hashes.doc_ids_for_instance("one")))
        _job(app, "one", "completed", DocStatus(recorded, "failed", "boom"))
    elif why == "everything removed":
        app.keys.assign("three", "obsidian", str(tmp_path / "three"), "")
        _job(app, "three", "completed", DocStatus("gone", "removed"))
    else:
        app.keys.assign("three", "obsidian", str(tmp_path / "three"), "")
        _job(app, "three", "completed")

    assert app.split("--instance", "two", "--apply") == 0


def test_a_folder_whose_own_documents_have_no_node_can_be_split(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A Word file with no requirements writes none."""
    app = _App(tmp_path)
    spec = next((FIXTURES / "sample_specs").rglob("*.docx"))
    for name in ("one", "two"):
        (tmp_path / name).mkdir()
        shutil.copy(spec, tmp_path / name / "shared.docx")
    Document().save(str(tmp_path / "two" / "notes.docx"))
    for name in ("one", "two"):
        app.instances.create_instance(name, name, "docx", str(tmp_path / name), ["neo4j"], now_iso())
        app.ran_before_keys(name)

    assert app.split("--instance", "two", "--apply") == 1
    assert "--own-without-nodes" in capsys.readouterr().err

    assert app.split("--instance", "two", "--apply", "--own-without-nodes") == 0
    assert "1 of its documents has no node" in capsys.readouterr().out


def _stopped_part_way(app: _App) -> None:
    def fail(self: Any, *args: Any) -> None:
        raise RuntimeError("stopped")

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(SourceKeyStore, "finish_split", fail)
        with pytest.raises(RuntimeError):
            app.split("--instance", "two", "--apply")


def test_recreating_the_instance_does_not_get_round_an_unfinished_split(tmp_path: Path) -> None:
    app = _colliding(tmp_path)
    _stopped_part_way(app)
    app.instances.delete_instance("two")
    app.instances.create_instance("again", "again", "obsidian", str(tmp_path / "two"), ["neo4j"], now_iso())

    with pytest.raises(SplitPendingError):
        app.run("again")


def test_cli_ingest_says_why_during_an_unfinished_split(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    app = _colliding(tmp_path)
    _stopped_part_way(app)
    args = cli.parse_args(
        ["ingest", "--source", "obsidian", "--path", str(tmp_path / "two"), "--sink", "neo4j",
         "--config", str(FIXTURES / CONFIGS["obsidian"]), "--db", app.db]
    )

    assert cli.run_ingest(args) == 1

    assert "split-ids" in capsys.readouterr().err


def test_a_graph_with_only_the_other_folders_word_files_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    app = _App(tmp_path)
    spec = next((FIXTURES / "sample_specs").rglob("*.docx"))
    for name, files in {"one": ["shared.docx"], "two": ["shared.docx", "own.docx"]}.items():
        (tmp_path / name).mkdir()
        for file in files:
            shutil.copy(spec, tmp_path / name / file)
        app.instances.create_instance(name, name, "docx", str(tmp_path / name), ["neo4j"], now_iso())
        app.ran_before_keys(name)
    own = next(iter(app.hashes.doc_ids_for_instance("two") - app.hashes.doc_ids_for_instance("one")))
    _query("MATCH (n {source_doc: $d}) DETACH DELETE n", d=own)
    before = _records(app)

    assert app.split("--instance", "two", "--apply") == 1

    assert os.environ["NEO4J_URI"] in capsys.readouterr().err
    assert _records(app) == before


@pytest.mark.parametrize("args", [(), ("--instance", "two")])
def test_listing_and_planning_both_say_which_records_are_incomplete(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], args: tuple[str, ...]
) -> None:
    app = _colliding(tmp_path)
    broken = DocStatus("never-recorded", "failed", "boom", label="Project/Broken.md")
    _job(app, "one", "completed", broken)

    assert app.split(*args) == 1

    error = capsys.readouterr().err
    assert "one" in error and "Project/Broken.md" in error
    # A `cli.py` run records no job, so it can't clear this.
    assert "from the app" in error


def test_recreating_an_incomplete_folder_does_not_get_round_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    app = _colliding(tmp_path)
    app.instances.delete_instance("one")
    app.instances.create_instance("again", "again", "obsidian", str(tmp_path / "one"), ["neo4j"], now_iso())
    before = (_graph(), _records(app))

    assert app.split("--instance", "two", "--apply") == 1

    assert "again" in capsys.readouterr().err
    assert (_graph(), _records(app)) == before


# ── saying what to run again ────────────────────────────────────────────


def _listed(app: _App, instance_id: str) -> str:
    return f"{instance_id}  {instance_id} ({app.tmp_path / instance_id})"


def test_after_apply_it_names_each_instance_to_run(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    app = _colliding(tmp_path)

    assert app.split("--instance", "two", "--apply") == 0

    after = capsys.readouterr().out.split("Run each of these Instances again:")[1]
    assert _listed(app, "one") in after and _listed(app, "two") in after


@pytest.mark.parametrize("deleted", [False, True])
def test_finishing_a_split_names_them_too(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], deleted: bool
) -> None:
    app = _colliding(tmp_path)
    _stopped_part_way(app)
    if deleted:
        app.instances.delete_instance("two")
    capsys.readouterr()

    assert app.split("--apply") == 0

    after = capsys.readouterr().out.split("Run each of these Instances again:")[1]
    assert _listed(app, "one") in after
    assert (_listed(app, "two") in after) is not deleted
    assert ("two  (deleted since)" in after) is deleted


def test_finishing_names_an_instance_recreated_meanwhile(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    app = _colliding(tmp_path)
    _stopped_part_way(app)
    app.instances.delete_instance("two")
    app.instances.create_instance("again", "again", "obsidian", str(tmp_path / "two"), ["neo4j"], now_iso())
    capsys.readouterr()

    assert app.split("--apply") == 0

    after = capsys.readouterr().out.split("Run each of these Instances again:")[1]
    assert f"again  again ({tmp_path / 'two'})" in after
