"""Editing a config re-reads the documents it was applied to (spec §6.1,
#172), through the real `Pipeline.run`, `HashStore` and source adapters."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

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
from app.pipeline.types import ExtractionResult, JobResult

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
    adapter: Any, source_path: object, store: HashStore, **kwargs: Any
) -> tuple[JobResult, DryRunSink]:
    """One run into a sink of its own, so it holds only what this run wrote."""
    sink = DryRunSink()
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
