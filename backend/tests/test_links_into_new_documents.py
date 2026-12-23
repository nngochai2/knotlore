"""Links into a document an Instance newly records are added by the notes that
already pointed at it, though those notes are unchanged (#109, ADR-0008). Run
through the real Obsidian adapter, pipeline and Neo4j sink."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from app.db.neo4j_client import get_driver
from app.jobs.store import CorrectionStore, HashStore, InstanceStore, connect, now_iso
from app.pipeline.core import Pipeline
from app.pipeline.registry import SOURCES
from app.pipeline.sinks.neo4j import Neo4jSink
from app.pipeline.types import ExtractionResult, JobResult, SinkReport

pytestmark = [pytest.mark.neo4j, pytest.mark.usefixtures("live_neo4j")]

CONFIG = str(Path(__file__).resolve().parent / "fixtures" / "obsidian_config.yml")


class _Vault:
    """One Obsidian Instance over a folder, with its own operational store."""

    def __init__(self, root: Path, notes: dict[str, str]) -> None:
        self.root = root
        conn = connect(":memory:")
        InstanceStore(conn).create_instance("i", "i", "obsidian", str(root), ["neo4j"], now_iso())
        self.hashes = HashStore(conn)
        self.corrections = CorrectionStore(conn)
        for rel, body in notes.items():
            self.write(rel, body)

    def write(self, rel: str, body: str = "") -> None:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")

    def remove(self, rel: str) -> None:
        (self.root / rel).unlink()

    def source(self) -> Any:
        factory, load_config = SOURCES["obsidian"]
        return factory(load_config(CONFIG))

    def run(self, *, source: Any = None, sink: Any = None, **kwargs: Any) -> JobResult:
        return Pipeline().run(
            source or self.source(),
            str(self.root),
            [sink or Neo4jSink()],
            None,
            lambda doc_id, fraction: None,
            store=self.hashes,
            instance_id="i",
            tombstones=self.corrections.tombstoned_edges,
            **kwargs,
        )


def _links() -> set[tuple[str, str, str]]:
    with get_driver().session() as session:
        rows = session.run("MATCH (a)-[r]->(b) RETURN a.name AS a, type(r) AS t, b.name AS b")
        return {(row["a"], row["t"], row["b"]) for row in rows}


def _outcomes(result: JobResult) -> list[str]:
    return sorted(status.outcome for status in result.doc_statuses)


A_TO_B = {("A", "LINKS_TO", "B")}


@pytest.fixture
def linked(tmp_path: Path) -> _Vault:
    """A links to B, already ingested."""
    vault = _Vault(tmp_path / "v", {"Project/A.md": "See [[B]].", "Project/B.md": "b"})
    vault.run()
    assert _links() == A_TO_B
    return vault


def test_a_removed_document_gets_its_links_back_when_restored(linked: _Vault) -> None:
    linked.remove("Project/B.md")
    linked.run()
    linked.write("Project/B.md", "b")

    result = linked.run()

    assert _links() == A_TO_B
    assert _outcomes(result) == ["skipped", "updated"]


def test_a_moved_document_keeps_the_links_into_it(linked: _Vault) -> None:
    linked.remove("Project/B.md")
    linked.write("Project/tasks/B.md", "b")

    linked.run()

    assert _links() == A_TO_B


def test_a_link_written_before_its_target_is_made_when_the_target_appears(tmp_path: Path) -> None:
    vault = _Vault(tmp_path / "v", {"Project/A.md": "See [[B]]."})
    vault.run()
    vault.write("Project/B.md", "b")

    vault.run()

    assert _links() == A_TO_B


def test_a_restored_tag_note_gets_its_tags_back(tmp_path: Path) -> None:
    vault = _Vault(
        tmp_path / "v",
        {"Project/A.md": "---\ntags: [billing]\n---\nbody", "Tags/billing.md": ""},
    )
    vault.run()
    before = _links()
    assert before == {("A", "TAGGED_WITH", "billing")}
    vault.remove("Tags/billing.md")
    vault.run()
    vault.write("Tags/billing.md")

    vault.run()

    assert _links() == before


def test_a_link_a_person_removed_stays_removed(linked: _Vault) -> None:
    source = linked.source()
    ids = {d.label: d.doc_id for d in source.discover(str(linked.root))}
    linked.corrections.log("delete", "LINKS_TO", ids["Project/A.md"], ids["Project/B.md"], None, "t")
    linked.remove("Project/B.md")
    linked.run()
    linked.write("Project/B.md", "b")

    linked.run()

    assert _links() == set()


def test_a_curated_link_stays_curated(tmp_path: Path) -> None:
    vault = _Vault(tmp_path / "v", {"Project/A.md": "See [[B]]."})
    vault.run()
    with get_driver().session() as session:
        session.run(
            "MATCH (a {name: 'A'}) MERGE (b {id: $id}) "
            "MERGE (a)-[:LINKS_TO {origin: 'curated'}]->(b)",
            id=_doc_id(vault, "Project/B.md", "b"),
        ).consume()

    vault.run()

    with get_driver().session() as session:
        origins = [r["o"] for r in session.run("MATCH ()-[r:LINKS_TO]->() RETURN r.origin AS o")]
    assert origins == ["curated"]


def _doc_id(vault: _Vault, rel: str, body: str) -> str:
    """Writes the note and returns the id it will be ingested under."""
    vault.write(rel, body)
    return next(d.doc_id for d in vault.source().discover(str(vault.root)) if d.label == rel)


class _FailsLinkOnlyWrites(Neo4jSink):
    def write(self, doc_id: str, result: ExtractionResult) -> SinkReport:
        if not result.entities:
            raise RuntimeError("graph unavailable")
        return super().write(doc_id, result)


def test_a_failed_pass_is_completed_by_the_next_run(tmp_path: Path) -> None:
    vault = _Vault(tmp_path / "v", {"Project/A.md": "See [[B]]."})
    vault.run()
    vault.write("Project/B.md", "b")

    failed = vault.run(sink=_FailsLinkOnlyWrites())

    assert _links() == set()
    warning = next(s.warning for s in failed.doc_statuses if s.outcome == "skipped")
    assert warning is not None and "graph unavailable" in warning

    retried = vault.run()

    assert _links() == A_TO_B
    assert _outcomes(retried) == ["skipped", "skipped"]


def test_a_run_cancelled_during_the_pass_is_completed_by_the_next_run(tmp_path: Path) -> None:
    vault = _Vault(tmp_path / "v", {"Project/A.md": "See [[C]].", "Project/B.md": "See [[C]]."})
    vault.run()
    vault.write("Project/C.md", "c")
    source = vault.source()
    loaded: list[str] = []
    load = source.load

    def counting_load(doc: Any) -> Any:
        loaded.append(doc.label)
        return load(doc)

    source.load = counting_load
    # C is loaded to be written, then A for its links: cancel before B's turn.
    vault.run(source=source, should_cancel=lambda: len(loaded) >= 2)
    assert _links() == {("A", "LINKS_TO", "C")}

    vault.run()

    assert _links() == {("A", "LINKS_TO", "C"), ("B", "LINKS_TO", "C")}


def test_a_cancelled_run_keeps_its_progress_and_its_links_follow(tmp_path: Path) -> None:
    vault = _Vault(tmp_path / "v", {"Project/A.md": "See [[C]]."})
    vault.run()
    vault.write("Project/B.md", "b")
    vault.write("Project/C.md", "c")
    written: list[str] = []
    source = vault.source()
    load = source.load

    def counting_load(doc: Any) -> Any:
        written.append(doc.label)
        return load(doc)

    source.load = counting_load
    # Cancel once one new note has been written, whichever comes first.
    vault.run(source=source, should_cancel=lambda: len(written) >= 1)

    result = vault.run()

    assert _links() == {("A", "LINKS_TO", "C")}
    # The note written before the cancel wasn't written again.
    assert _outcomes(result) == ["skipped", "skipped", "updated"]


def test_once_the_links_are_in_an_unchanged_vault_is_not_read_again(linked: _Vault) -> None:
    source = linked.source()
    loaded: list[str] = []
    load = source.load
    source.load = lambda doc: loaded.append(doc.label) or load(doc)

    result = linked.run(source=source)

    assert loaded == []
    assert _outcomes(result) == ["skipped", "skipped"]
