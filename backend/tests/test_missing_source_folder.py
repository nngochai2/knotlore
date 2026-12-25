"""A source folder that can't be read in full fails the run, rather than
reading as every document in it having been removed (#122)."""

from __future__ import annotations

import asyncio
import os
import shutil
import sys
from collections.abc import Collection, Iterator
from pathlib import Path
from typing import Any

import pytest

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

import cli
from app.jobs.runner import JobRunner
from app.jobs.store import HashStore, connect, now_iso
from app.runtime import DockerRuntime
from app.pipeline.core import Pipeline
from app.pipeline.registry import SOURCES
from app.pipeline.sources.base import EmptySourceError, SourceNotFoundError, SourceUnavailableError
from app.pipeline.types import DeleteReport, ExtractionResult, JobResult, SinkReport

FIXTURES = Path(__file__).resolve().parent / "fixtures"
CONFIGS = {"obsidian": FIXTURES / "obsidian_config.yml", "docx": FIXTURES / "br_requirements.yml"}


class _Sink:
    sink_type = "dryrun"

    def __init__(self) -> None:
        self.deletes: list[str] = []

    def write(self, doc_id: str, result: ExtractionResult) -> SinkReport:
        return SinkReport(sink_type=self.sink_type)

    def delete_non_curated_for_doc(self, doc_id: str, *, keep: Collection[str] = ()) -> DeleteReport:
        self.deletes.append(doc_id)
        return DeleteReport(deleted_count=0)


class _Instance:
    """A folder with one document at its top and one in a subfolder, already
    ingested."""

    def __init__(self, source_type: str, tmp_path: Path) -> None:
        self.source_type = source_type
        self.root = tmp_path / "source"
        if source_type == "obsidian":
            self.top, self.nested = self.root / "Project/A.md", self.root / "Project/sub/B.md"
            self.nested.parent.mkdir(parents=True)
            self.top.write_text("a", encoding="utf-8")
            self.nested.write_text("b", encoding="utf-8")
        else:
            spec = next((FIXTURES / "sample_specs").rglob("*.docx"))
            self.top, self.nested = self.root / "a.docx", self.root / "sub/b.docx"
            self.nested.parent.mkdir(parents=True)
            shutil.copy(spec, self.top)
            shutil.copy(spec, self.nested)
        self.hashes = HashStore(connect(":memory:"))
        self.sink = _Sink()
        assert _outcomes(self.run()) == ["updated", "updated"]
        self.sink.deletes.clear()

    def run(self, *, allow_empty_source: bool = False) -> JobResult:
        factory, load_config = SOURCES[self.source_type]
        config = load_config(str(CONFIGS[self.source_type]))
        return Pipeline().run(
            factory(config),
            str(self.root),
            [self.sink],
            config,
            lambda doc_id, fraction: None,
            store=self.hashes,
            instance_id="i",
            allow_empty_source=allow_empty_source,
        )

    def assert_run_fails_and_removes_nothing(
        self, naming: Path, error: type[SourceUnavailableError] = SourceUnavailableError
    ) -> None:
        recorded = self.hashes.doc_ids_for_instance("i")
        with pytest.raises(error) as raised:
            self.run()
        assert str(naming) in str(raised.value)
        assert self.sink.deletes == []
        assert self.hashes.doc_ids_for_instance("i") == recorded


def _outcomes(result: JobResult) -> list[str]:
    return sorted(status.outcome for status in result.doc_statuses)


@pytest.fixture(params=["obsidian", "docx"])
def instance(request: pytest.FixtureRequest, tmp_path: Path) -> _Instance:
    return _Instance(request.param, tmp_path)


def test_a_missing_folder_fails_the_run_and_the_next_one_resumes(instance: _Instance) -> None:
    away = instance.root.with_name("renamed")
    instance.root.rename(away)

    instance.assert_run_fails_and_removes_nothing(instance.root, SourceNotFoundError)

    away.rename(instance.root)
    assert _outcomes(instance.run()) == ["skipped", "skipped"]


def test_a_path_that_is_a_file_fails_the_run(instance: _Instance) -> None:
    shutil.rmtree(instance.root)
    instance.root.write_text("not a folder", encoding="utf-8")

    instance.assert_run_fails_and_removes_nothing(instance.root)


@pytest.fixture
def lock() -> Iterator[Any]:
    """Makes a folder unreadable for the length of a test."""
    locked: list[Path] = []

    def _lock(folder: Path) -> None:
        folder.chmod(0)
        locked.append(folder)
        if os.access(folder, os.R_OK):
            pytest.skip("this user can read any folder")

    yield _lock
    for folder in locked:
        folder.chmod(0o755)


@pytest.mark.parametrize("which", ["root", "subfolder"])
def test_an_unreadable_folder_fails_the_run(instance: _Instance, lock: Any, which: str) -> None:
    folder = instance.root if which == "root" else instance.nested.parent
    lock(folder)

    instance.assert_run_fails_and_removes_nothing(folder)


@pytest.mark.parametrize("name", [".trash", "Archive"])
def test_an_unreadable_folder_an_obsidian_vault_ignores_does_not_fail_the_run(
    tmp_path: Path, lock: Any, name: str
) -> None:
    """Hidden folders and those outside `include_folders` hold no documents."""
    instance = _Instance("obsidian", tmp_path)
    ignored = instance.root / name
    ignored.mkdir()
    lock(ignored)

    assert _outcomes(instance.run()) == ["skipped", "skipped"]


def test_removing_documents_still_cleans_them_up(instance: _Instance) -> None:
    instance.nested.unlink()
    assert _outcomes(instance.run()) == ["removed", "skipped"]

    # The last one, in a folder that is still there, needs saying so (#139).
    instance.top.unlink()
    assert _outcomes(instance.run(allow_empty_source=True)) == ["removed"]
    assert len(instance.sink.deletes) == 2


def test_a_folder_found_empty_fails_the_run_and_the_next_one_resumes(instance: _Instance) -> None:
    """An empty folder where the Instance had documents, such as a Docker
    mount whose host folder is gone (#139)."""
    away = instance.root.with_name("away")
    instance.root.rename(away)
    instance.root.mkdir()

    instance.assert_run_fails_and_removes_nothing(instance.root, EmptySourceError)

    instance.root.rmdir()
    away.rename(instance.root)
    assert _outcomes(instance.run()) == ["skipped", "skipped"]


def test_a_folder_found_empty_is_emptied_when_the_run_says_so(instance: _Instance) -> None:
    shutil.rmtree(instance.root)
    instance.root.mkdir()

    assert _outcomes(instance.run(allow_empty_source=True)) == ["removed", "removed"]
    assert len(instance.sink.deletes) == 2
    assert instance.hashes.doc_ids_for_instance("i") == set()
    # Nothing recorded any more, so an empty folder is just empty.
    assert _outcomes(instance.run()) == []


def test_an_empty_folder_with_nothing_recorded_runs(tmp_path: Path) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()
    factory, load_config = SOURCES["obsidian"]
    config = load_config(str(CONFIGS["obsidian"]))

    result = Pipeline().run(
        factory(config), str(empty), [_Sink()], config, lambda doc_id, fraction: None,
        store=HashStore(connect(":memory:")), instance_id="i",
    )

    assert result.doc_statuses == []


def test_cli_refuses_an_empty_folder_unless_told(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    vault = tmp_path / "vault"
    (vault / "Project").mkdir(parents=True)
    note = vault / "Project/A.md"
    note.write_text("a", encoding="utf-8")
    db = tmp_path / "k.sqlite3"

    def ingest(*extra: str) -> int:
        return cli.run_ingest(
            cli.parse_args(
                ["ingest", "--source", "obsidian", "--path", str(vault), "--sink", "dryrun",
                 "--config", str(CONFIGS["obsidian"]), "--db", str(db), *extra]
            )
        )

    assert ingest() == 0
    note.unlink()
    capsys.readouterr()
    assert ingest() == 1
    assert "--allow-empty-source" in capsys.readouterr().err
    assert ingest("--allow-empty-source") == 0
    assert "1 removed" in capsys.readouterr().out


def test_cli_exits_with_the_reason(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    missing = tmp_path / "nowhere"
    args = cli.parse_args(
        ["ingest", "--source", "obsidian", "--path", str(missing), "--sink", "dryrun",
         "--config", str(CONFIGS["obsidian"])]
    )

    assert cli.run_ingest(args) == 1
    assert str(missing) in capsys.readouterr().err


async def test_the_job_fails_and_names_the_folder(tmp_path: Path) -> None:
    missing = tmp_path / "nowhere"
    runner = JobRunner(connect(":memory:"), sinks={"dryrun": _Sink})
    runner.instances.create_instance("i", "i", "obsidian", str(missing), ["dryrun"], now_iso())

    job_id = await runner.start(
        "i", "obsidian", str(missing), ["dryrun"], "cfg", str(CONFIGS["obsidian"])
    )
    await asyncio.gather(*runner._tasks.values())

    job = runner.store.get_job(job_id)
    assert job is not None and job.status == "failed"
    assert job.error is not None and str(missing) in job.error
    assert job.error_code == "source_not_found"
    # Not in Docker, so nothing about it.
    assert "Docker" not in job.error


async def _run_job(runner: JobRunner, path: Path, *, allow_empty_source: bool = False) -> Any:
    job_id = await runner.start(
        "i", "obsidian", str(path), ["dryrun"], "cfg", str(CONFIGS["obsidian"]),
        allow_empty_source=allow_empty_source,
    )
    await asyncio.gather(*runner._tasks.values())
    job = runner.store.get_job(job_id)
    assert job is not None
    return job


async def test_in_docker_a_missing_folder_says_what_the_container_can_see(tmp_path: Path) -> None:
    missing = tmp_path / "nowhere"
    runner = JobRunner(
        connect(":memory:"),
        sinks={"dryrun": _Sink},
        docker=DockerRuntime(sources_path="/sources", sources_host="./sources", sample_path="/app/sample"),
    )
    runner.instances.create_instance("i", "i", "obsidian", str(missing), ["dryrun"], now_iso())

    job = await _run_job(runner, missing)

    assert job.status == "failed" and job.error_code == "source_not_found"
    assert str(missing) in job.error
    for told in ("Docker", "/sources", "/app/sample", "KNOTLORE_SOURCES", "./sources"):
        assert told in job.error


async def test_a_job_on_a_folder_found_empty_fails_unless_it_allows_it(tmp_path: Path) -> None:
    vault = tmp_path / "vault"
    (vault / "Project").mkdir(parents=True)
    note = vault / "Project/A.md"
    note.write_text("a", encoding="utf-8")
    runner = JobRunner(connect(":memory:"), sinks={"dryrun": _Sink})
    runner.instances.create_instance("i", "i", "obsidian", str(vault), ["dryrun"], now_iso())
    assert (await _run_job(runner, vault)).status == "completed"
    note.unlink()

    refused = await _run_job(runner, vault)
    assert refused.status == "failed" and refused.error_code == "empty_source"
    assert str(vault) in refused.error and "Nothing was removed" in refused.error

    allowed = await _run_job(runner, vault, allow_empty_source=True)
    assert allowed.status == "completed" and allowed.error_code is None
    assert [s.outcome for s in allowed.result.doc_statuses] == ["removed"]
