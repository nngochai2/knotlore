"""What the pipeline lets a folder source do that the Git history source needs
(#30, ADR-0048): leave settings out of the config fingerprint, name a document
apart from its id, and have source keys without ever being split."""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from app import split_ids
from app.jobs import store as job_store
from app.jobs.store import HashStore, InstanceStore, JobStore, SourceKeyStore, connect, now_iso
from app.pipeline import registry
from app.pipeline.core import Pipeline
from app.pipeline.source_keys import source_key_for
from app.pipeline.sources import ids
from app.pipeline.sources.ids import canonical_path, default_source_key, document_id
from app.pipeline.types import DeleteReport, ExtractionResult, LoadedDoc, SinkReport, SourceDoc


@dataclass(frozen=True)
class _Config:
    pattern: str = "BR"
    since: str = ""


class _Source:
    source_type = "fake"
    source_key = ""

    def __init__(self, docs: list[SourceDoc]) -> None:
        self.docs = docs

    def discover(self, source_path: str) -> list[SourceDoc]:
        return self.docs

    def load(self, doc: SourceDoc) -> LoadedDoc:
        return LoadedDoc(doc=doc, content="")

    def extract(self, loaded: LoadedDoc, config: Any) -> ExtractionResult:
        return ExtractionResult(doc_id=loaded.doc.doc_id)


class _Graph:
    """A graph sink that holds `held`: doc id -> content hashes."""

    sink_type = "neo4j"

    def __init__(self, held: dict[str, set[str]] | None = None) -> None:
        self.held = held or {}

    def write(self, doc_id: str, result: ExtractionResult) -> SinkReport:
        return SinkReport(sink_type=self.sink_type)

    def delete_non_curated_for_doc(self, doc_id: str, *, keep: Collection[str] = ()) -> DeleteReport:
        return DeleteReport(deleted_count=0)

    def content_hashes_by_doc(self, doc_ids: list[str]) -> dict[str, set[str]]:
        return {d: self.held[d] for d in doc_ids if d in self.held}


# --- settings left out of the fingerprint ------------------------------------


def test_changing_a_setting_left_out_of_the_fingerprint_reads_no_document_again() -> None:
    class Ranged(_Source):
        unfingerprinted_settings = frozenset({"since"})

    store = HashStore(connect(":memory:"))

    def outcome(config: _Config) -> str:
        result = Pipeline().run(
            Ranged([SourceDoc("a", "/a", "hash-a")]),
            "/repo",
            [_Graph()],
            config,
            lambda doc_id, fraction: None,
            store=store,
            instance_id="one",
        )
        return result.doc_statuses[0].outcome

    assert outcome(_Config()) == "updated"
    assert outcome(_Config(since="2025-01-01")) == "skipped"
    assert outcome(_Config(pattern="REQ", since="2025-01-01")) == "updated"


# --- a label apart from the id -----------------------------------------------

_SHA = "1a2b3c4d5e6f7a8b9c0d1a2b3c4d5e6f7a8b9c0d"
_LABEL = "1a2b3c4d5e6f Fix invoice rounding"


def _commit(key: str = "") -> SourceDoc:
    return SourceDoc(document_id(key, _SHA), "/repo", "hash", label=_LABEL, id_name=_SHA)


def test_the_graph_is_searched_for_a_document_by_its_id_name(tmp_path: Path) -> None:
    keys = SourceKeyStore(connect(":memory:"))
    default = default_source_key(canonical_path(str(tmp_path)))
    # Another folder's key already, so only finding it in the graph gives it.
    graph = _Graph({document_id(default, _SHA): {"hash"}})

    assert source_key_for(keys, "one", _Source([_commit()]), str(tmp_path), [graph]) == default


def test_content_without_a_key_is_adopted_under_its_id_name_and_keeps_its_label(tmp_path: Path) -> None:
    conn = connect(":memory:")
    keys = SourceKeyStore(conn)
    InstanceStore(conn).create_instance("one", "one", "fake", str(tmp_path), ["neo4j"], now_iso())

    key = source_key_for(keys, "one", _Source([_commit()]), str(tmp_path), [_Graph({_commit().doc_id: {"hash"}})])

    assert key == ""
    assert [(d.doc_id, d.label) for d in keys.recorded_documents()] == [(_commit().doc_id, _LABEL)]


# --- folder sources that are never split -------------------------------------


def test_split_ids_leaves_out_a_folder_source_that_always_had_keys(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder_sources = ids.FOLDER_SOURCES | {"fake"}
    for module in (ids, registry, job_store, split_ids):
        monkeypatch.setattr(module, "FOLDER_SOURCES", folder_sources, raising=False)
    conn = connect(":memory:")
    keys, instances, hashes, jobs = SourceKeyStore(conn), InstanceStore(conn), HashStore(conn), JobStore(conn)
    # Two that record the same document, as two on one clone do.
    for name in ("one", "two"):
        instances.create_instance(name, name, "fake", str(tmp_path / name), ["neo4j"], now_iso())
        hashes.set_hash(name, "shared", "hash", now_iso(), label=_LABEL)
    # And one whose first run failed before it had a key.
    instances.create_instance("three", "three", "fake", str(tmp_path / "three"), ["neo4j"], now_iso())
    jobs.create_job("job", "three", "fake", str(tmp_path / "three"), ["neo4j"], "cfg", now_iso())
    jobs.fail_job("job", "no such repository", now_iso())

    assert split_ids.collisions(keys) == []
