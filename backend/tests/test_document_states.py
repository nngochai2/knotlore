"""The latest state of each document of an Instance (#211): what the source's
page lists. Driven through `Pipeline.run`, read through `HashStore.documents`."""

from __future__ import annotations

from pathlib import Path

import pytest
from fakes_jobs import RecordingSink

from app.jobs.store import HashStore, InstanceStore, JobStore, connect
from app.pipeline.core import Pipeline
from app.pipeline.rules.schema import load_rule_file
from app.pipeline.sources.base import EmptySourceError, SourceNotFoundError
from app.pipeline.sources.docx import DocxSourceAdapter
from app.pipeline.types import DocStatus, ExtractionResult, JobResult, LoadedDoc, Relationship, SourceDoc


class Folder:
    """A source whose documents a test changes between runs."""

    source_type = "fake"

    def __init__(self, *names: str) -> None:
        self.files: dict[str, str] = {name: "v1" for name in names}
        self.warnings: dict[str, str] = {}
        self.broken: dict[str, str] = {}
        self.missing = False
        self.stop_at: str | None = None

    def discover(self, source_path: str) -> list[SourceDoc]:
        if self.missing:
            raise SourceNotFoundError("no such folder")
        return [SourceDoc(name, name, version, label=f"{name}.docx") for name, version in self.files.items()]

    def load(self, doc: SourceDoc) -> LoadedDoc:
        if doc.doc_id == self.stop_at:
            # Not an `Exception`, so the run ends here as a killed server's would.
            raise KeyboardInterrupt
        if doc.doc_id in self.broken:
            raise ValueError(self.broken[doc.doc_id])
        return LoadedDoc(doc=doc, content="")

    def extract(self, loaded: LoadedDoc, config: object) -> ExtractionResult:
        return ExtractionResult(
            doc_id=loaded.doc.doc_id,
            content_hash=loaded.doc.content_hash,
            document_warning=self.warnings.get(loaded.doc.doc_id),
        )


@pytest.fixture
def store() -> HashStore:
    return HashStore(connect(":memory:"))


def run(store: HashStore, folder: Folder, **options: object) -> JobResult:
    return Pipeline().run(
        source=folder,
        source_path="specs",
        sinks=[RecordingSink()],
        config={},
        progress=lambda doc_id, fraction: None,
        store=store,
        instance_id="one",
        **options,  # type: ignore[arg-type]
    )


def states(store: HashStore) -> dict[str, tuple[str, str | None, str | None]]:
    return {d.doc_id: (d.state, d.warning, d.error) for d in store.documents("one")}


def test_a_read_document_is_listed_with_its_name_and_when_it_was_read(store):
    run(store, Folder("a"))

    [document] = store.documents("one")

    assert (document.label, document.state) == ("a.docx", "read")
    assert document.last_read_at is not None


def test_a_warning_stays_when_later_runs_skip_the_document(store):
    folder = Folder("a")
    folder.warnings["a"] = "No text for REQ-2."
    run(store, folder)
    read_at = store.documents("one")[0].last_read_at

    for _ in range(3):
        run(store, folder)

    assert states(store) == {"a": ("warning", "No text for REQ-2.", None)}
    assert store.documents("one")[0].last_read_at == read_at


def test_reading_it_again_without_a_warning_clears_it(store):
    folder = Folder("a")
    folder.warnings["a"] = "No text for REQ-2."
    run(store, folder)

    folder.files["a"] = "v2"
    folder.warnings.clear()
    run(store, folder)

    assert states(store) == {"a": ("read", None, None)}


def test_a_document_that_never_read_is_listed_as_failed(store):
    folder = Folder("a")
    folder.broken["a"] = "not a Word file"

    run(store, folder)

    assert states(store) == {"a": ("failed", None, "not a Word file")}
    assert store.documents("one")[0].last_read_at is None


def test_a_failure_keeps_when_it_was_last_read(store):
    folder = Folder("a")
    run(store, folder)
    read_at = store.documents("one")[0].last_read_at

    folder.files["a"] = "v2"
    folder.broken["a"] = "damaged"
    run(store, folder)

    assert states(store) == {"a": ("failed", None, "damaged")}
    assert store.documents("one")[0].last_read_at == read_at


def test_a_removed_document_is_not_listed(store):
    folder = Folder("a", "b")
    run(store, folder)

    del folder.files["b"]
    run(store, folder)

    assert list(states(store)) == ["a"]


def test_a_document_that_only_ever_failed_is_dropped_once_it_is_gone(store):
    folder = Folder("a", "b")
    folder.broken["b"] = "damaged"
    run(store, folder)

    del folder.files["b"]
    run(store, folder)

    assert list(states(store)) == ["a"]


def test_an_empty_or_missing_folder_does_not_empty_the_list(store):
    folder = Folder("a", "b")
    folder.broken["b"] = "damaged"
    run(store, folder)
    before = states(store)

    folder.files.clear()
    with pytest.raises(EmptySourceError):
        run(store, folder)
    folder.missing = True
    with pytest.raises(SourceNotFoundError):
        run(store, folder)

    assert states(store) == before


def test_an_emptied_folder_of_unreadable_documents_keeps_them_listed(store):
    """Nothing is recorded, so the run succeeds (ADR-0008)."""
    folder = Folder("a")
    folder.broken["a"] = "damaged"
    run(store, folder)

    folder.files.clear()
    run(store, folder)

    assert list(states(store)) == ["a"]


def test_a_folder_confirmed_empty_empties_the_list(store):
    folder = Folder("a", "b")
    folder.broken["b"] = "damaged"
    run(store, folder)

    folder.files.clear()
    run(store, folder, allow_empty_source=True)

    assert states(store) == {}


def test_a_run_stopped_between_two_documents_keeps_what_it_read(store):
    folder = Folder("a", "b")
    folder.warnings["a"] = "No text for REQ-2."
    folder.stop_at = "b"

    with pytest.raises(KeyboardInterrupt):
        run(store, folder)

    assert states(store) == {"a": ("warning", "No text for REQ-2.", None)}


def test_each_instance_lists_its_own_documents(store):
    run(store, Folder("a"))

    assert store.documents("two") == []


# The upgrade of a database from before `doc_states`.


def _job(conn, n: int, result: JobResult | str, status: str = "completed") -> None:
    jobs = JobStore(conn)
    jobs.create_job(f"job{n}", "one", "fake", "specs", ["dryrun"], "cfg", f"2026-01-0{n}")
    if isinstance(result, str):
        conn.execute("UPDATE jobs SET status = ?, result = ? WHERE id = ?", (status, result, f"job{n}"))
        conn.commit()
    else:
        jobs.complete_job(f"job{n}", status, result, f"2026-01-0{n}")


def _old_database(path: str, *recorded: str):
    """One with hash rows for `recorded` and no states."""
    conn = connect(path)
    InstanceStore(conn).create_instance("one", "One", "fake", "specs", ["dryrun"], "2026-01-01")
    for doc_id in recorded:
        HashStore(conn).set_hash("one", doc_id, "v1", "2026-01-01")
    conn.execute("DROP TABLE doc_states")
    conn.commit()
    return conn


def _upgraded(path: str) -> dict[str, tuple[str | None, str, str | None, str | None]]:
    store = HashStore(connect(path))
    return {d.doc_id: (d.label, d.state, d.warning, d.error) for d in store.documents("one")}


def test_an_upgrade_takes_states_from_the_job_history(tmp_path):
    path = str(tmp_path / "db.sqlite")
    conn = _old_database(path, "warned", "plain", "unrun")
    _job(
        conn,
        1,
        JobResult(
            [
                DocStatus("warned", "updated", warning="No text for REQ-2.", label="warned.docx"),
                DocStatus("plain", "updated", label="plain.docx"),
                DocStatus("never", "failed", "damaged", label="never.docx"),
                DocStatus("gone", "failed", "damaged", label="gone.docx"),
            ]
        ),
    )
    _job(
        conn,
        2,
        JobResult(
            [
                DocStatus("warned", "skipped", label="warned.docx"),
                DocStatus("plain", "skipped", label="plain.docx"),
                DocStatus("never", "failed", "still damaged", label="never.docx"),
            ]
        ),
    )
    conn.close()
    expected = {
        "warned": ("warned.docx", "warning", "No text for REQ-2.", None),
        "plain": ("plain.docx", "read", None, None),
        "never": ("never.docx", "failed", None, "still damaged"),
        # Recorded, with no job to say anything about it.
        "unrun": (None, "read", None, None),
    }

    assert _upgraded(path) == expected
    assert _upgraded(path) == expected


def test_an_upgrade_passes_over_a_result_it_cannot_read(tmp_path):
    path = str(tmp_path / "db.sqlite")
    conn = _old_database(path, "a")
    _job(conn, 1, JobResult([DocStatus("a", "updated", warning="Old.", label="a.docx")]))
    _job(conn, 2, "{not json")
    _job(conn, 3, '{"doc_statuses": [{"nothing": 1}], "orphans": []}')
    conn.close()

    assert _upgraded(path) == {"a": ("a.docx", "warning", "Old.", None)}


def test_deleting_a_source_deletes_its_states():
    conn = connect(":memory:")
    InstanceStore(conn).create_instance("one", "One", "fake", "specs", ["dryrun"], "2026-01-01")
    HashStore(conn).record_failure("one", "a", "a.docx", "damaged")

    InstanceStore(conn).delete_instance("one")

    assert HashStore(conn).documents("one") == []


class Linked(Folder):
    """One whose documents link to "b", which arrives later (#109)."""

    links_resolve_against_other_documents = True

    def __init__(self, *names: str) -> None:
        super().__init__(*names)
        self.unlinkable = False
        self.extracted: list[str] = []

    def extract(self, loaded: LoadedDoc, config: object) -> ExtractionResult:
        name = loaded.doc.doc_id
        self.extracted.append(name)
        if name == "a" and self.unlinkable and self.extracted.count("a") > 0:
            raise ValueError("graph is down")
        link = () if name == "b" else (Relationship(name, "b", "LINKS_TO", "explicit"),)
        return ExtractionResult(doc_id=name, content_hash=loaded.doc.content_hash, relationships=link)


def test_a_missing_link_warning_stays_until_the_links_are_written(store):
    folder = Linked("a")
    run(store, folder)
    folder.files["b"] = "v1"
    folder.unlinkable = True
    run(store, folder)
    assert states(store)["a"][0] == "warning"

    # A run cancelled before it gets to the links.
    stop = iter([False, False])
    run(store, folder, should_cancel=lambda: next(stop, True))
    assert states(store)["a"][0] == "warning"

    folder.unlinkable = False
    run(store, folder)
    assert states(store)["a"] == ("read", None, None)


def test_a_file_that_is_not_word_says_so_without_its_path(store, tmp_path):
    (tmp_path / "specs").mkdir()
    (tmp_path / "specs" / "broken.docx").write_bytes(b"not a zip")
    rules = Path(__file__).parent / "fixtures" / "br_requirements.yml"

    result = Pipeline().run(
        source=DocxSourceAdapter(load_rule_file(rules)),
        source_path=str(tmp_path / "specs"),
        sinks=[RecordingSink()],
        config={},
        progress=lambda doc_id, fraction: None,
        store=store,
        instance_id="one",
    )

    [document] = store.documents("one")
    assert document.error == (
        "This file couldn't be opened as a Word document. It may be damaged, or not a .docx file."
    )
    # The run keeps what the library said, and which file.
    assert "not a zip file" in (result.doc_statuses[0].error or "")
    assert "broken.docx" in (result.doc_statuses[0].error or "")


def test_another_failure_names_the_document_not_the_path_on_the_server(store):
    class Elsewhere(Folder):
        def discover(self, source_path: str) -> list[SourceDoc]:
            return [SourceDoc("a", "/server/specs/a.docx", "v1", label="a.docx")]

    folder = Elsewhere("a")
    folder.broken["a"] = "bad table in /server/specs/a.docx"

    run(store, folder)

    assert store.documents("one")[0].error == "bad table in a.docx"
