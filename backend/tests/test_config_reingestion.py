"""Editing a config re-reads the documents it was applied to (spec §6.1,
#172), through the real `Pipeline.run`, `HashStore` and source adapters."""

from __future__ import annotations

import shutil
import sqlite3
from pathlib import Path
from typing import Any

import pytest
import yaml
from docx import Document as DocxDocument

from app.jobs.store import HashStore, connect
from app.pipeline.core import Pipeline
from app.pipeline.rules.schema import rule_file_from_dict
from app.pipeline.sinks.dryrun import DryRunSink
from app.pipeline.sources.azure_devops.adapter import AzureDevOpsSourceAdapter
from app.pipeline.sources.azure_devops.config import azure_devops_config_from_dict
from app.pipeline.sources.docx import DocxSourceAdapter
from app.pipeline.sources.obsidian import ObsidianSourceAdapter, obsidian_config_from_dict
from app.pipeline.types import ExtractionResult, JobResult, SinkReport
from test_ado_pipeline import OwnershipGraph
from test_incremental_reingestion import StatefulGraphSink

FIXTURES = Path(__file__).resolve().parent / "fixtures"

DOCX_RULES: dict[str, Any] = {
    "name": "Spec rules",
    "node_label": "REQUIREMENT",
    "id_pattern": r"^BR\d+$",
}
ADO_RULES: dict[str, Any] = {
    "name": "Sample project",
    "requirement_id": {"pattern": r"\bBR[-\s]?(\d+)\b", "flags": "IGNORECASE", "format": "BR{:02d}"},
    "code_roots": [{"name": "billing", "prefixes": ["$/Sample/Main/", "$/Sample/Dev/"]}],
}


def _obsidian_rules() -> dict[str, Any]:
    text = (FIXTURES / "obsidian_config.yml").read_text(encoding="utf-8")
    rules: dict[str, Any] = yaml.safe_load(text)
    return rules


def _spec_folder(tmp_path: Path) -> Path:
    folder = tmp_path / "specs"
    folder.mkdir()
    document = DocxDocument()
    cells = document.add_table(rows=1, cols=2).rows[0].cells
    cells[0].text, cells[1].text = "REQ-1", "The system shall round totals."
    document.save(str(folder / "spec.docx"))
    return folder


def _copy(name: str, tmp_path: Path) -> Path:
    dest = tmp_path / name
    shutil.copytree(FIXTURES / name, dest)
    return dest


def _run(
    adapter: Any, source_path: object, store: HashStore, sink: Any = None, **kwargs: Any
) -> tuple[JobResult, Any]:
    """One run. Without a `sink` it gets its own, which then holds only what
    this run wrote."""
    sink = sink if sink is not None else DryRunSink()
    config = getattr(adapter, "rule_file", None) or adapter.config
    result = Pipeline().run(
        adapter,
        str(source_path),
        [sink],
        config,
        progress=lambda doc_id, fraction: None,
        store=store,
        instance_id="instance",
        **kwargs,
    )
    return result, sink


def _run_docx(folder: Path, store: HashStore, rules: dict[str, Any]) -> tuple[JobResult, DryRunSink]:
    return _run(DocxSourceAdapter(rule_file_from_dict(rules)), folder, store)


def _run_obsidian(vault: Path, store: HashStore, rules: dict[str, Any]) -> tuple[JobResult, DryRunSink]:
    return _run(ObsidianSourceAdapter(obsidian_config_from_dict(rules)), vault, store)


def _run_ado(project: Path, store: HashStore, rules: dict[str, Any]) -> tuple[JobResult, DryRunSink]:
    adapter = AzureDevOpsSourceAdapter(azure_devops_config_from_dict(rules))
    return _run(adapter, f"fixture:{project}", store)


def _outcomes(result: JobResult) -> set[str]:
    return {s.outcome for s in result.doc_statuses}


def _entities(sink: DryRunSink) -> list[tuple[str, str]]:
    results: list[ExtractionResult] = list(sink.results.values())
    return [(e.type, e.name) for r in results for e in r.entities]


def test_docx_documents_are_read_again_when_the_id_pattern_changes(tmp_path: Path) -> None:
    folder, store = _spec_folder(tmp_path), HashStore(connect(":memory:"))
    first, sink = _run_docx(folder, store, DOCX_RULES)
    assert _outcomes(first) == {"updated"}
    assert _entities(sink) == []

    second, sink = _run_docx(folder, store, {**DOCX_RULES, "id_pattern": r"^REQ-\d+$"})

    assert _outcomes(second) == {"updated"}
    assert [type_ for type_, _name in _entities(sink)] == ["REQUIREMENT"]


def test_obsidian_notes_are_read_again_when_a_folder_type_changes(tmp_path: Path) -> None:
    vault, store = _copy("vault", tmp_path), HashStore(connect(":memory:"))
    rules = _obsidian_rules()
    _first, sink = _run_obsidian(vault, store, rules)
    assert ("ARCHITECTURE", "Auth Service") in _entities(sink)

    rules["subfolder_type_map"]["architecture"] = "DECISION"
    second, sink = _run_obsidian(vault, store, rules)

    assert _outcomes(second) == {"updated"}
    assert ("DECISION", "Auth Service") in _entities(sink)


def test_azure_devops_documents_are_read_again_when_the_id_format_changes(tmp_path: Path) -> None:
    project, store = _copy("azure_devops", tmp_path), HashStore(connect(":memory:"))
    first, _sink = _run_ado(project, store, ADO_RULES)

    reformatted = {**ADO_RULES, "requirement_id": {**ADO_RULES["requirement_id"], "format": "REQ-{}"}}
    second, sink = _run_ado(project, store, reformatted)

    assert _outcomes(second) == {"updated"}
    # Still all work items before all changesets (ADR-0037).
    assert [s.doc_id for s in second.doc_statuses] == [s.doc_id for s in first.doc_statuses]
    ids = {
        requirement_id
        for result in sink.results.values()
        for e in result.entities
        for requirement_id in e.properties.get("requirement_ids", [])
    }
    assert ids and all(i.startswith("REQ-") for i in ids)


def _rewritten(rules: dict[str, Any]) -> dict[str, Any]:
    """The same config as someone might save it again: renamed, its keys in
    another order, with comments."""

    def reordered(value: Any) -> Any:
        if isinstance(value, dict):
            return {key: reordered(value[key]) for key in reversed(value)}
        return [reordered(item) for item in value] if isinstance(value, list) else value

    renamed = {**rules, "name": "Another name"} if "name" in rules else rules
    text = "# a comment\n" + yaml.safe_dump(reordered(renamed), sort_keys=False)
    parsed: dict[str, Any] = yaml.safe_load(text)
    return parsed


def test_a_new_name_comments_and_key_order_skip_every_document(tmp_path: Path) -> None:
    cases = [
        (_run_docx, _spec_folder(tmp_path), DOCX_RULES),
        (_run_obsidian, _copy("vault", tmp_path), _obsidian_rules()),
        (_run_ado, _copy("azure_devops", tmp_path), ADO_RULES),
    ]
    for run, folder, rules in cases:
        store = HashStore(connect(":memory:"))
        run(folder, store, rules)

        second, sink = run(folder, store, _rewritten(rules))

        assert _outcomes(second) == {"skipped"}, run.__name__
        assert sink.results == {}, run.__name__


@pytest.mark.parametrize("edit", ["curated", "deleted"])
def test_a_persons_edit_survives_a_re_read_caused_by_a_config_change(tmp_path: Path, edit: str) -> None:
    vault, store = _copy("vault", tmp_path), HashStore(connect(":memory:"))
    rules, graph = _obsidian_rules(), StatefulGraphSink()
    _run(ObsidianSourceAdapter(obsidian_config_from_dict(rules)), vault, store, sink=graph)
    key = next(key for key in graph.rels if key[2] == "FIXES")
    from_id, to_id, rel_type = key
    tombstoned: set[tuple[str, str, str]] = set()
    if edit == "curated":
        graph.rels[key]["origin"] = "curated"
    else:
        del graph.rels[key]
        tombstoned.add((from_id, rel_type, to_id))

    rules["subfolder_type_map"]["architecture"] = "DECISION"
    second, _sink = _run(
        ObsidianSourceAdapter(obsidian_config_from_dict(rules)),
        vault,
        store,
        sink=graph,
        tombstones=lambda: tombstoned,
    )

    assert _outcomes(second) == {"updated"}
    if edit == "curated":
        assert graph.rels[key]["origin"] == "curated"
    else:
        assert key not in graph.rels


def test_changesets_keep_their_references_through_a_config_change(tmp_path: Path) -> None:
    project, store = _copy("azure_devops", tmp_path), HashStore(connect(":memory:"))
    graph = OwnershipGraph()

    def run(rules: dict[str, Any]) -> None:
        adapter = AzureDevOpsSourceAdapter(azure_devops_config_from_dict(rules))
        _run(adapter, f"fixture:{project}", store, sink=graph)

    run(ADO_RULES)
    references = {key for key in graph.rels if key[1] == "REFERENCES"}
    assert references

    run({**ADO_RULES, "requirement_id": {**ADO_RULES["requirement_id"], "format": "REQ-{}"}})

    assert {key for key in graph.rels if key[1] == "REFERENCES"} == references


# `doc_hashes` as v0.1.4 created it.
_V014_DOC_HASHES = """
CREATE TABLE doc_hashes (
    instance_id TEXT NOT NULL,
    doc_id TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    prompt_version TEXT,
    model TEXT,
    updated_at TEXT NOT NULL,
    label TEXT,
    PRIMARY KEY (instance_id, doc_id)
)
"""


def test_a_database_from_v0_1_4_re_reads_once_and_then_skips(tmp_path: Path) -> None:
    folder = _spec_folder(tmp_path)
    [doc] = DocxSourceAdapter(rule_file_from_dict(DOCX_RULES)).discover(str(folder))
    db = str(tmp_path / "knotlore.sqlite3")
    old = sqlite3.connect(db)
    old.execute(_V014_DOC_HASHES)
    old.execute(
        "INSERT INTO doc_hashes VALUES ('instance', ?, ?, NULL, NULL, 't', 'spec.docx')",
        (doc.doc_id, doc.content_hash),
    )
    old.commit()
    old.close()

    store = HashStore(connect(db))
    first, _sink = _run_docx(folder, store, DOCX_RULES)
    second, _sink = _run_docx(folder, HashStore(connect(db)), DOCX_RULES)

    assert _outcomes(first) == {"updated"}
    assert _outcomes(second) == {"skipped"}


def test_documents_are_read_again_when_the_parser_changes(tmp_path: Path) -> None:
    folder, store = _spec_folder(tmp_path), HashStore(connect(":memory:"))
    _run_docx(folder, store, DOCX_RULES)

    newer = DocxSourceAdapter(rule_file_from_dict(DOCX_RULES))
    newer.parser_version += 1
    second, _sink = _run(newer, folder, store)

    assert _outcomes(second) == {"updated"}


class _FailingSink(DryRunSink):
    def write(self, doc_id: str, result: ExtractionResult) -> SinkReport:
        raise ConnectionError("graph went away")


def test_a_re_read_that_fails_is_retried_even_if_the_edit_is_undone(tmp_path: Path) -> None:
    folder, store = _spec_folder(tmp_path), HashStore(connect(":memory:"))
    _run_docx(folder, store, DOCX_RULES)
    edited = {**DOCX_RULES, "id_pattern": r"^REQ-\d+$"}
    failed, _sink = _run(
        DocxSourceAdapter(rule_file_from_dict(edited)), folder, store, sink=_FailingSink()
    )
    assert _outcomes(failed) == {"failed"}

    # The cleanup ran before the write failed, so the graph holds nothing now.
    third, _sink = _run_docx(folder, store, DOCX_RULES)

    assert _outcomes(third) == {"updated"}
