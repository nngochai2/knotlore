"""Obsidian and docx ids include a per-Instance source key (#105, ADR-0044).
Real adapters, pipeline, operational store and Neo4j sink."""

from __future__ import annotations

import shutil
import sys
import threading
import hashlib
from pathlib import Path
from typing import Any

import pytest

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

import cli
from app.db.neo4j_client import get_driver
from app.jobs.store import HashStore, InstanceStore, JobStore, SourceKeyStore, connect, now_iso
from app.pipeline.core import Pipeline
from app.pipeline.source_keys import GraphLookupError, source_key_for
from app.pipeline.registry import SOURCES
from app.pipeline.sinks.dryrun import DryRunSink
from app.pipeline.sinks.neo4j import Neo4jSink
from app.pipeline.types import ExtractionResult, JobResult, SinkReport

pytestmark = [pytest.mark.neo4j, pytest.mark.usefixtures("live_neo4j")]

FIXTURES = Path(__file__).resolve().parent / "fixtures"
CONFIGS = {"obsidian": "obsidian_config.yml", "docx": "br_requirements.yml"}


class _CountingSink(Neo4jSink):
    def __init__(self) -> None:
        super().__init__()
        self.writes = 0

    def write(self, doc_id: str, result: ExtractionResult) -> SinkReport:
        self.writes += 1
        return super().write(doc_id, result)


class _Knotlore:
    """One operational store, on disk so it can be reopened or lost."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.open()

    def open(self) -> None:
        self.conn = connect(str(self.db_path))
        self.instances = InstanceStore(self.conn)
        self.hashes = HashStore(self.conn)
        self.keys = SourceKeyStore(self.conn)

    def lose_database(self) -> None:
        self.conn.close()
        self.db_path.unlink()
        self.open()

    def add(
        self, instance_id: str, folder: Path | str, source_type: str = "obsidian", sink: str = "neo4j"
    ) -> str:
        self.instances.create_instance(instance_id, instance_id, source_type, str(folder), [sink], now_iso())
        return instance_id

    def run(self, instance_id: str, *, keyed: bool = True) -> tuple[JobResult, int]:
        """The result, and how many documents were written. `keyed=False`
        ingests as versions before source keys did."""
        instance = self.instances.get_instance(instance_id)
        assert instance is not None
        factory, load_config = SOURCES[instance.source_type]
        config = load_config(str(FIXTURES / CONFIGS[instance.source_type]))
        sink: Any = DryRunSink() if instance.sinks == ["dryrun"] else _CountingSink()
        result = Pipeline().run(
            factory(config),
            instance.source_path,
            [sink],
            config,
            lambda doc_id, fraction: None,
            store=self.hashes,
            instance_id=instance_id,
            keys=self.keys if keyed else None,
        )
        assert not [s for s in result.doc_statuses if s.outcome == "failed"], result.doc_statuses
        return result, getattr(sink, "writes", 0)


def _vault(root: Path, notes: dict[str, str]) -> Path:
    for name, body in notes.items():
        path = root / "Project" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")
    return root


def _nodes() -> dict[str, str]:
    """id -> name of every node."""
    with get_driver().session() as session:
        rows = session.run("MATCH (n) RETURN n.id AS id, n.name AS name")
        return {row["id"]: row["name"] for row in rows}


def _links() -> set[tuple[str, str]]:
    with get_driver().session() as session:
        rows = session.run("MATCH (a)-[r]->(b) RETURN a.id AS a, b.id AS b")
        return {(row["a"], row["b"]) for row in rows}


def _outcomes(result: JobResult) -> list[str]:
    return sorted(s.outcome for s in result.doc_statuses)


def _ids(result: JobResult) -> set[str]:
    return {s.doc_id for s in result.doc_statuses}


NOTES = {"A.md": "See [[B]].", "B.md": "b"}


@pytest.fixture
def app(tmp_path: Path) -> _Knotlore:
    return _Knotlore(tmp_path / "db.sqlite3")


# ── upgrading ───────────────────────────────────────────────────────────


def _downgrade(app: _Knotlore) -> None:
    """Back to the v0.1.1 schema."""
    app.conn.execute("ALTER TABLE instances DROP COLUMN source_key")
    app.conn.execute("DROP TABLE source_keys")
    app.conn.commit()
    app.conn.close()


def test_upgrading_changes_no_id(app: _Knotlore, tmp_path: Path) -> None:
    app.add("i", _vault(tmp_path / "v", NOTES))
    app.run("i", keyed=False)
    before = (_nodes(), _links())
    _downgrade(app)

    app.open()
    result, writes = app.run("i")

    assert (_outcomes(result), writes) == (["skipped", "skipped"], 0)
    assert (_nodes(), _links()) == before
    assert app.keys.key("i") == ""


def test_upgrading_gives_the_empty_key_only_to_instances_that_have_run(
    app: _Knotlore, tmp_path: Path
) -> None:
    app.add("by-job", "/a")
    JobStore(app.conn).create_job("j", "by-job", "obsidian", "/a", ["neo4j"], "cfg", now_iso())
    app.add("by-rows", "/b")
    app.hashes.set_hash("by-rows", "d", "h", "t")
    app.add("never", "/c")
    _downgrade(app)

    app.open()

    assert [app.keys.key(i) for i in ("by-job", "by-rows", "never")] == ["", "", None]


def test_an_instance_that_ran_without_a_key_keeps_the_empty_one(app: _Knotlore, tmp_path: Path) -> None:
    """As after going back a version and forward again."""
    app.add("i", _vault(tmp_path / "v", NOTES))
    app.run("i", keyed=False)

    result, writes = app.run("i")

    assert (app.keys.key("i"), writes) == ("", 0)


# ── folders can't share nodes ───────────────────────────────────────────


def test_two_folders_with_the_same_layout_share_no_node(app: _Knotlore, tmp_path: Path) -> None:
    app.add("one", _vault(tmp_path / "one", NOTES))
    app.add("two", _vault(tmp_path / "two", NOTES))

    first, _ = app.run("one")
    second, _ = app.run("two")

    assert not _ids(first) & _ids(second)
    assert len(_nodes()) == 4 and len(_links()) == 2

    (tmp_path / "two/Project/B.md").unlink()
    app.run("two")

    assert sorted(_nodes().values()) == ["A", "A", "B"]
    assert _ids(first) <= set(_nodes())


def test_docx_requirements_are_kept_apart_too(app: _Knotlore, tmp_path: Path) -> None:
    for name in ("one", "two"):
        (tmp_path / name).mkdir()
        shutil.copy(next((FIXTURES / "sample_specs").rglob("*.docx")), tmp_path / name / "spec.docx")
        app.add(name, tmp_path / name, "docx")

    app.run("one")
    single = len(_nodes())
    app.run("two")

    assert len(_nodes()) == 2 * single


# ── the four first-run rules ────────────────────────────────────────────


def test_rule_1_recreating_an_instance_keeps_its_ids(app: _Knotlore, tmp_path: Path) -> None:
    folder = _vault(tmp_path / "v", NOTES)
    app.add("i", folder)
    first, _ = app.run("i")
    before = _nodes()
    app.instances.delete_instance("i")

    app.add("again", folder)
    second, _ = app.run("again")

    assert _ids(second) == _ids(first)
    assert _nodes() == before


def test_rule_2_a_lost_database_finds_its_content_again(app: _Knotlore, tmp_path: Path) -> None:
    folder = _vault(tmp_path / "v", NOTES)
    app.add("i", folder)
    app.run("i")
    before = (_nodes(), _links())
    app.lose_database()

    app.add("i", folder)
    app.run("i")

    assert (_nodes(), _links()) == before


def _legacy_leftovers(app: _Knotlore, folder: Path, notes: dict[str, str]) -> set[str]:
    """Content an earlier version ingested, whose records are gone."""
    app.add("old", _vault(folder, notes))
    result, _ = app.run("old", keyed=False)
    app.lose_database()
    return _ids(result)


def test_rule_3_adopts_unclaimed_content_that_mostly_matches(app: _Knotlore, tmp_path: Path) -> None:
    folder = tmp_path / "v"
    old_ids = _legacy_leftovers(app, folder, {"A.md": "a", "B.md": "b", "C.md": "c"})
    _vault(folder, {"C.md": "changed"})
    app.add("i", folder)

    result, _ = app.run("i")

    assert app.keys.key("i") == ""
    assert _ids(result) == old_ids and len(_nodes()) == 3


def test_rule_3_does_not_adopt_when_only_half_matches(app: _Knotlore, tmp_path: Path) -> None:
    folder = tmp_path / "v"
    old_ids = _legacy_leftovers(app, folder, {"A.md": "a", "B.md": "b"})
    _vault(folder, {"B.md": "changed"})
    app.add("i", folder)

    result, _ = app.run("i")

    assert app.keys.key("i")
    assert not _ids(result) & old_ids and len(_nodes()) == 4


def test_rule_3_leaves_content_another_instance_claims(app: _Knotlore, tmp_path: Path) -> None:
    app.add("old", _vault(tmp_path / "old", NOTES))
    first, _ = app.run("old", keyed=False)
    app.add("new", _vault(tmp_path / "new", NOTES))

    second, _ = app.run("new")

    assert app.keys.key("new") and not _ids(first) & _ids(second)


# A note a release before #157 read differently: the link is below its `Tags:` line.
TAGGED_NOTES = {"A.md": "Tags: [[t]]\n\nSee [[B]].", "B.md": "b"}


def _as_recorded_before_157(app: _Knotlore, notes: dict[str, str]) -> None:
    """Those releases recorded the md5 of each note's text, in the graph and in
    the hash rows, and wrote no link from below the `Tags:` line."""
    with get_driver().session() as session:
        for name, text in notes.items():
            old = hashlib.md5(text.encode()).hexdigest()
            row = session.run(
                "MATCH (n) WHERE n.name = $name SET n.content_hash = $old RETURN n.id AS id",
                name=name.removesuffix(".md"),
                old=old,
            ).single()
            assert row is not None
            app.conn.execute("UPDATE doc_hashes SET content_hash = ? WHERE doc_id = ?", (old, row["id"]))
        session.run("MATCH ()-[r]->() DELETE r").consume()
    app.conn.commit()


def test_the_next_run_reads_again_a_note_the_header_fix_reads_differently(
    app: _Knotlore, tmp_path: Path
) -> None:
    app.add("i", _vault(tmp_path / "v", TAGGED_NOTES))
    app.run("i")
    links = _links()
    _as_recorded_before_157(app, TAGGED_NOTES)

    result, written = app.run("i")

    assert written == 1 and _outcomes(result) == ["skipped", "updated"]
    assert links and _links() == links


def test_rule_3_adopts_content_recorded_before_the_header_fix(app: _Knotlore, tmp_path: Path) -> None:
    folder = tmp_path / "v"
    old_ids = _legacy_leftovers(app, folder, TAGGED_NOTES)
    _as_recorded_before_157(app, TAGGED_NOTES)
    # B changes, so only A can carry the match over half.
    _vault(folder, {"B.md": "changed", "C.md": "c"})
    app.add("i", folder)
    with get_driver().session() as session:
        session.run("MATCH (n {name: 'B'}) DETACH DELETE n").consume()

    result, _ = app.run("i")

    assert app.keys.key("i") == ""
    assert old_ids <= _ids(result) | set(_nodes())


def test_rule_4_a_path_reused_after_a_move_gets_another_key(app: _Knotlore, tmp_path: Path) -> None:
    old, new = tmp_path / "v", tmp_path / "moved"
    app.add("moved", _vault(old, NOTES))
    first, _ = app.run("moved")
    old.rename(new)
    app.instances.update_instance("moved", now_iso(), source_path=str(new))
    app.add("newcomer", _vault(old, NOTES))

    second, _ = app.run("newcomer")
    again, writes = app.run("moved")

    assert app.keys.key("newcomer") != app.keys.key("moved")
    assert not _ids(first) & _ids(second)
    assert (_ids(again), writes) == (_ids(first), 0)


# ── keeping the key ─────────────────────────────────────────────────────


def test_changing_an_instances_path_keeps_its_ids(app: _Knotlore, tmp_path: Path) -> None:
    app.add("i", _vault(tmp_path / "v", NOTES))
    first, _ = app.run("i")
    (tmp_path / "v").rename(tmp_path / "moved")

    app.instances.update_instance("i", now_iso(), source_path=str(tmp_path / "moved"))
    second, writes = app.run("i")

    assert (_ids(second), writes) == (_ids(first), 0)

    # Deleted and recreated at the new path: the key moved with it.
    app.instances.delete_instance("i")
    app.add("again", tmp_path / "moved")
    third, _ = app.run("again")
    assert _ids(third) == _ids(first)


def test_one_folder_spelled_two_ways_has_one_key(
    app: _Knotlore, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _vault(tmp_path / "v", NOTES)
    monkeypatch.chdir(tmp_path)
    app.add("relative", "v")
    # A second spelling is refused now; earlier versions stored such pairs.
    app.conn.execute(
        "INSERT INTO instances (id, name, source_type, source_path, sinks, created_at, updated_at) "
        "VALUES ('absolute', 'absolute', 'obsidian', ?, '[\"neo4j\"]', 't', 't')",
        (str(tmp_path / "v"),),
    )
    app.conn.commit()

    app.run("relative")
    app.run("absolute")

    assert app.keys.key("relative") == app.keys.key("absolute")
    assert len(_nodes()) == 2


def test_without_an_instance_ids_are_unkeyed(tmp_path: Path) -> None:
    """Preview, parity tests and `cli.py` without `--db`."""
    factory, load_config = SOURCES["obsidian"]
    source: Any = factory(load_config(str(FIXTURES / CONFIGS["obsidian"])))

    docs = source.discover(str(_vault(tmp_path / "v", {"A.md": "a"})))

    # sha1("Project/A.md")
    assert [d.doc_id for d in docs] == ["277bcc393ae84eb9"]


# ── dry runs stay out of the graph's decisions ──────────────────────────


def test_a_dry_run_does_not_decide_the_graphs_key(app: _Knotlore, tmp_path: Path) -> None:
    folder = tmp_path / "v"
    old_ids = _legacy_leftovers(app, folder, NOTES)
    app.add("dry", folder, sink="dryrun")
    app.run("dry")
    own_key = app.keys.key("dry")

    app.add("i", folder)
    result, _ = app.run("i")

    assert app.keys.key("i") == "" and _ids(result) == old_ids
    # The dry run's own ids stay what they were.
    app.run("dry")
    assert own_key and app.keys.key("dry") == own_key


def test_a_dry_run_from_before_keys_claims_nothing(app: _Knotlore, tmp_path: Path) -> None:
    folder = tmp_path / "v"
    old_ids = _legacy_leftovers(app, folder, NOTES)
    app.add("dry", folder, sink="dryrun")
    app.run("dry", keyed=False)
    _downgrade(app)
    app.open()
    assert app.keys.key("dry") == ""
    assert app.keys.remembered("obsidian", str(folder)) is None

    app.add("i", folder)
    result, _ = app.run("i")

    assert app.keys.key("i") == "" and _ids(result) == old_ids


@pytest.mark.parametrize("graph_first", [True, False])
def test_moving_a_dry_run_moves_no_remembered_key(
    app: _Knotlore, tmp_path: Path, graph_first: bool
) -> None:
    folder = _vault(tmp_path / "v", NOTES)
    app.add("i", folder)
    app.add("dry", folder, sink="dryrun")
    for instance_id in ("i", "dry") if graph_first else ("dry", "i"):
        app.run(instance_id)
    key = app.keys.key("i")

    app.instances.update_instance("dry", now_iso(), source_path=str(tmp_path / "elsewhere"))

    assert app.keys.remembered("obsidian", str(folder)) == key
    assert app.keys.remembered("obsidian", str(tmp_path / "elsewhere")) is None


def test_a_moved_dry_run_does_not_take_a_key_from_the_graph(app: _Knotlore, tmp_path: Path) -> None:
    folder = _vault(tmp_path / "v", NOTES)
    app.add("i", folder)
    first, _ = app.run("i")
    app.instances.delete_instance("i")
    app.lose_database()
    app.add("dry", folder, sink="dryrun")
    app.run("dry")
    app.instances.update_instance("dry", now_iso(), source_path=str(tmp_path / "elsewhere"))

    app.add("again", folder)
    second, _ = app.run("again")

    assert _ids(second) == _ids(first)


# ── deciding ────────────────────────────────────────────────────────────


def _source(vault: Path) -> Any:
    factory, load_config = SOURCES["obsidian"]
    return factory(load_config(str(FIXTURES / CONFIGS["obsidian"])))


def _two_new_instances(app: _Knotlore, tmp_path: Path) -> dict[str, Path]:
    """Two folders that both match content no Instance claims."""
    _legacy_leftovers(app, tmp_path / "old", NOTES)
    folders = {name: _vault(tmp_path / name, NOTES) for name in ("one", "two")}
    for name, folder in folders.items():
        app.add(name, folder)
    return folders


def test_content_is_adopted_once_even_before_any_hash_row(app: _Knotlore, tmp_path: Path) -> None:
    folders = _two_new_instances(app, tmp_path)

    keys = [
        source_key_for(app.keys, name, _source(folder), str(folder), [Neo4jSink()])
        for name, folder in folders.items()
    ]

    assert keys[0] == "" and keys[1] != ""


def test_two_instances_deciding_at_once_cannot_both_adopt(
    app: _Knotlore, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folders = _two_new_instances(app, tmp_path)
    looking, carry_on = threading.Event(), threading.Event()
    claim = app.keys.claim

    def pause_once(instance_id: str, labels: dict[str, str], updated_at: str) -> None:
        """Holds the first decision between seeing what's claimed and claiming."""
        if not looking.is_set():
            looking.set()
            assert carry_on.wait(timeout=5)
        claim(instance_id, labels, updated_at)

    monkeypatch.setattr(app.keys, "claim", pause_once)
    keys: dict[str, str] = {}

    def decide(name: str) -> None:
        folder = folders[name]
        keys[name] = source_key_for(app.keys, name, _source(folder), str(folder), [Neo4jSink()])

    first = threading.Thread(target=decide, args=("one",))
    second = threading.Thread(target=decide, args=("two",))
    first.start()
    assert looking.wait(timeout=5)
    second.start()
    second.join(timeout=1)
    carry_on.set()
    first.join(timeout=5)
    second.join(timeout=5)

    assert keys["one"] == "" and keys["two"] != ""


def _first_run_that_stops(app: _Knotlore, folder: Path, how: str) -> None:
    """Instance "one"'s first run: it decides, then is cancelled, or fails to
    read its files. (A write that fails has already stripped the old content
    hashes, so nothing is left for another folder to match.)"""
    factory, load_config = SOURCES["obsidian"]
    config = load_config(str(FIXTURES / CONFIGS["obsidian"]))
    source = factory(config)
    loaded: list[str] = []
    load = source.load

    def load_or_fail(document: Any) -> Any:
        loaded.append(document.doc_id)
        if how == "failed to read":
            raise OSError("permission denied")
        return load(document)

    source.load = load_or_fail
    written_before_cancel = {"cancelled before any write": 0, "cancelled after one": 1}.get(how)
    Pipeline().run(
        source,
        str(folder),
        [Neo4jSink()],
        config,
        lambda doc_id, fraction: None,
        store=app.hashes,
        instance_id="one",
        keys=app.keys,
        should_cancel=None
        if written_before_cancel is None
        else lambda: len(loaded) >= written_before_cancel,
    )


STOPPED = ["cancelled before any write", "cancelled after one", "failed to read"]


@pytest.mark.parametrize("how", STOPPED)
def test_adopted_content_stays_claimed_across_a_restart(
    app: _Knotlore, tmp_path: Path, how: str
) -> None:
    """The run that adopted it didn't finish, then the server restarted: the
    claim has to be on record, or a second folder adopts the same nodes."""
    folders = _two_new_instances(app, tmp_path)
    _first_run_that_stops(app, folders["one"], how)
    assert app.keys.key("one") == ""
    app.open()  # a restart

    second, _ = app.run("two")
    first, _ = app.run("one")

    assert app.keys.key("two") != ""
    assert not _ids(first) & _ids(second)


@pytest.mark.parametrize("how", ["cancelled before any write", "failed to read"])
def test_a_claim_does_not_stop_the_next_run_writing_every_document(
    app: _Knotlore, tmp_path: Path, how: str
) -> None:
    folders = _two_new_instances(app, tmp_path)
    _first_run_that_stops(app, folders["one"], how)

    result, writes = app.run("one")

    assert (_outcomes(result), writes) == (["updated", "updated"], 2)
    after, writes = app.run("one")
    assert (_outcomes(after), writes) == (["skipped", "skipped"], 0)


def test_a_claimed_document_whose_file_is_gone_is_removed(app: _Knotlore, tmp_path: Path) -> None:
    folders = _two_new_instances(app, tmp_path)
    _first_run_that_stops(app, folders["one"], "cancelled before any write")
    (folders["one"] / "Project/B.md").unlink()

    result, _ = app.run("one")

    assert _outcomes(result) == ["removed", "updated"]
    assert sorted(_nodes().values()) == ["A"]
    assert app.hashes.doc_ids_for_instance("one") == _ids(result) - {
        s.doc_id for s in result.doc_statuses if s.outcome == "removed"
    }


def test_changing_the_path_releases_a_claim_on_content_never_written(
    app: _Knotlore, tmp_path: Path
) -> None:
    """A first run that stopped, then a different folder: what the Instance
    claimed but never wrote isn't its to remove."""
    folders = _two_new_instances(app, tmp_path)
    _first_run_that_stops(app, folders["one"], "cancelled before any write")
    old = _nodes()
    other = _vault(tmp_path / "different", {"Z.md": "z"})

    app.instances.update_instance("one", now_iso(), source_path=str(other))
    result, _ = app.run("one")

    assert _outcomes(result) == ["updated"]
    assert old.items() <= _nodes().items()


def test_a_folder_moved_after_a_stopped_first_run_keeps_the_adopted_ids(
    app: _Knotlore, tmp_path: Path
) -> None:
    folders = _two_new_instances(app, tmp_path)
    _first_run_that_stops(app, folders["one"], "cancelled before any write")
    old = set(_nodes())
    folders["one"].rename(tmp_path / "moved")

    app.instances.update_instance("one", now_iso(), source_path=str(tmp_path / "moved"))
    result, _ = app.run("one")

    assert _ids(result) == old == set(_nodes())


def test_naming_the_same_folder_differently_keeps_the_claim(
    app: _Knotlore, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folders = _two_new_instances(app, tmp_path)
    _first_run_that_stops(app, folders["one"], "cancelled before any write")
    claimed = app.hashes.doc_ids_for_instance("one")
    monkeypatch.chdir(tmp_path)

    app.instances.update_instance("one", now_iso(), source_path="one")

    assert claimed and app.hashes.doc_ids_for_instance("one") == claimed


def test_a_split_leaves_the_other_sides_claim_releasable(app: _Knotlore, tmp_path: Path) -> None:
    """An Instance that adopted content and couldn't read its files is split
    from: what it never wrote still isn't its to remove."""
    folders = _two_new_instances(app, tmp_path)
    _first_run_that_stops(app, folders["one"], "failed to read")
    app.run("two", keyed=False)  # ran before keys, on the same ids
    app.keys.assign("two", "obsidian", str(folders["two"]), "")
    split = ["split-ids", "--db", str(app.db_path), "--instance", "two", "--apply"]
    assert cli.run_split_ids(cli.parse_args(split)) == 0
    claimed = app.hashes.doc_ids_for_instance("one") & set(_nodes())
    (tmp_path / "different").mkdir()

    app.instances.update_instance("one", now_iso(), source_path=str(tmp_path / "different"))
    app.run("one")

    assert len(claimed) == 2
    assert claimed <= set(_nodes())


class _NoGraph(Neo4jSink):
    def content_hashes_by_doc(self, doc_ids: Any) -> dict[str, set[str]]:
        raise ConnectionError("connection refused")


def test_an_unreachable_graph_is_named_and_decides_nothing(app: _Knotlore, tmp_path: Path) -> None:
    folder = _vault(tmp_path / "v", NOTES)
    app.add("i", folder)

    with pytest.raises(GraphLookupError, match="Couldn't read the graph.*connection refused"):
        source_key_for(app.keys, "i", _source(folder), str(folder), [_NoGraph()])

    assert app.keys.key("i") is None


# ── links into newly recorded documents (#109) on keyed Instances ───────


def _links_between(app: _Knotlore) -> set[tuple[str, str]]:
    """Every link as ("instance/note", "instance/note"), by whose records each
    end is in. A node in no Instance's records shows as its id."""
    names = _nodes()
    owners = {
        doc_id: f"{instance_id}/{names[doc_id]}"
        for instance_id in ("one", "two")
        for doc_id in app.hashes.doc_ids_for_instance(instance_id)
        if doc_id in names
    }
    return {(owners.get(a, a), owners.get(b, b)) for a, b in _links()}


@pytest.fixture
def two_vaults(app: _Knotlore, tmp_path: Path) -> _Knotlore:
    """Two vaults with the same layout, each A linking to B and to a C that
    isn't written yet."""
    for name in ("one", "two"):
        app.add(name, _vault(tmp_path / name, {"A.md": "See [[B]] and [[C]].", "B.md": "b"}))
        app.run(name)
    assert app.keys.key("one") and app.keys.key("two") and app.keys.key("one") != app.keys.key("two")
    return app


BOTH_A_TO_B = {("one/A", "one/B"), ("two/A", "two/B")}


def test_a_restored_note_gets_its_links_back_on_a_keyed_instance(
    two_vaults: _Knotlore, tmp_path: Path
) -> None:
    assert _links_between(two_vaults) == BOTH_A_TO_B
    note = tmp_path / "two/Project/B.md"
    note.unlink()
    two_vaults.run("two")
    assert _links_between(two_vaults) == {("one/A", "one/B")}
    note.write_text("b", encoding="utf-8")

    result, _ = two_vaults.run("two")

    assert _outcomes(result) == ["skipped", "updated"]  # A wasn't rewritten
    assert _links_between(two_vaults) == BOTH_A_TO_B


def test_a_later_target_is_linked_only_within_its_own_vault(
    two_vaults: _Knotlore, tmp_path: Path
) -> None:
    (tmp_path / "one/Project/C.md").write_text("c", encoding="utf-8")

    two_vaults.run("one")
    two_vaults.run("two")

    assert _links_between(two_vaults) == BOTH_A_TO_B | {("one/A", "one/C")}

    (tmp_path / "two/Project/C.md").write_text("c", encoding="utf-8")
    two_vaults.run("two")

    assert _links_between(two_vaults) == BOTH_A_TO_B | {("one/A", "one/C"), ("two/A", "two/C")}
