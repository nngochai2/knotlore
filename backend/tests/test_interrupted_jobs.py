"""A job row left pending or running by a stopped server is failed when the
server next starts (#127). Nothing is running it, and nothing ever will."""

from __future__ import annotations

import shutil
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

import cli
from app.jobs.store import InstanceStore, JobStore, connect, now_iso
from app.main import create_app
from app.pipeline.types import JobResult
from fakes_jobs import ControllableSource, RecordingSink, ScriptedSource, doc, write_configs

FIXTURES = Path(__file__).resolve().parent / "fixtures"


@contextmanager
def _server(db_path: str, tmp_path: Path, source: ScriptedSource | None = None) -> Iterator[TestClient]:
    """The app, started and stopped as a server would."""
    configs = tmp_path / "configs"
    configs.mkdir(exist_ok=True)
    write_configs(str(configs), "cfg")
    fake = source or ScriptedSource([])
    app = create_app(
        db_path=db_path,
        configs_dir=str(configs),
        sources={"fake": (lambda config: fake, lambda path: None)},
        sinks={"dryrun": lambda: RecordingSink()},
    )
    with TestClient(app) as client:
        yield client


def _jobs_in_every_state(db_path: str) -> JobStore:
    conn = connect(db_path)
    InstanceStore(conn).create_instance("i", "A", "fake", "/a", ["dryrun"], now_iso())
    jobs = JobStore(conn)
    for job_id in ("pending", "running", "completed", "failed", "cancelled"):
        jobs.create_job(job_id, "i", "fake", "/a", ["dryrun"], "cfg", "t0")
    jobs.mark_running("running", "t1")
    jobs.record_progress("running", 0.5, "t2")
    jobs.complete_job("completed", "completed", JobResult(), "t1")
    jobs.fail_job("failed", "its own reason", "t1")
    jobs.complete_job("cancelled", "cancelled", JobResult(), "t1")
    return jobs


def test_starting_the_server_fails_the_jobs_nothing_is_running(tmp_path: Path) -> None:
    db_path = str(tmp_path / "db.sqlite3")
    jobs = _jobs_in_every_state(db_path)
    finished = [jobs.get_job(i) for i in ("completed", "failed", "cancelled")]

    with _server(db_path, tmp_path) as client:
        for job_id in ("pending", "running"):
            job = client.get(f"/api/jobs/{job_id}").json()
            assert job["status"] == "failed"
            assert job["error"] == "The server stopped during this job. Run it again to continue."
            assert job["updated_at"] not in ("t0", "t1", "t2")
        assert client.get("/api/jobs/running").json()["progress"] == 0.5

    assert [jobs.get_job(i) for i in ("completed", "failed", "cancelled")] == finished


def test_opening_the_database_from_cli_changes_no_job(tmp_path: Path) -> None:
    """`cli.py` may run beside a server whose jobs are live."""
    db_path = str(tmp_path / "db.sqlite3")
    jobs = _jobs_in_every_state(db_path)
    before = jobs.list_jobs()
    vault = tmp_path / "vault"
    (vault / "Project").mkdir(parents=True)
    (vault / "Project" / "A.md").write_text("a", encoding="utf-8")
    config = tmp_path / "obsidian.yml"
    shutil.copy(FIXTURES / "obsidian_config.yml", config)

    args = cli.parse_args(
        ["ingest", "--source", "obsidian", "--path", str(vault), "--sink", "dryrun",
         "--config", str(config), "--db", db_path]
    )

    assert cli.run_ingest(args) == 0
    assert jobs.list_jobs() == before


def _wait_for(client: TestClient, job_id: str, *statuses: str) -> dict:
    deadline = time.monotonic() + 5
    while True:
        job = client.get(f"/api/jobs/{job_id}").json()
        if job["status"] in statuses:
            return job
        assert time.monotonic() < deadline, job
        time.sleep(0.02)


class _BlocksOnSecondDoc(ControllableSource):
    def load(self, doc):  # type: ignore[no-untyped-def]
        if doc.doc_id == "a":
            return ScriptedSource.load(self, doc)
        return super().load(doc)


def test_running_again_after_a_restart_skips_what_was_written(tmp_path: Path) -> None:
    db_path = str(tmp_path / "db.sqlite3")
    docs = [doc("a"), doc("b")]
    stopped = _BlocksOnSecondDoc(docs)
    with _server(db_path, tmp_path, stopped) as old:
        instance_id = old.post(
            "/api/instances",
            json={"source_type": "fake", "source_path": "/a", "sinks": ["dryrun"]},
        ).json()["instance_id"]
        body = {"instance_id": instance_id, "config_id": "cfg"}
        job_id = old.post("/api/jobs", json=body).json()["job_id"]
        assert stopped.started.wait(timeout=5)
        try:
            # The old server is stuck mid-job, as good as gone.
            with _server(db_path, tmp_path, ScriptedSource(docs)) as new:
                assert new.get(f"/api/jobs/{job_id}").json()["status"] == "failed"
                again = new.post("/api/jobs", json=body).json()["job_id"]
                statuses = _wait_for(new, again, "completed", "failed")["doc_statuses"]
                assert [(s["doc_id"], s["outcome"]) for s in statuses] == [
                    ("a", "skipped"),
                    ("b", "updated"),
                ]
        finally:
            stopped.release.set()


def test_a_job_that_completes_after_being_failed_keeps_no_error(tmp_path: Path) -> None:
    """A second server started on a live database (which uvicorn does before
    it finds the port taken) fails jobs that then go on to finish."""
    db_path = str(tmp_path / "db.sqlite3")
    source = ControllableSource([doc("a")])
    with _server(db_path, tmp_path, source) as live:
        instance_id = live.post(
            "/api/instances",
            json={"source_type": "fake", "source_path": "/a", "sinks": ["dryrun"]},
        ).json()["instance_id"]
        body = {"instance_id": instance_id, "config_id": "cfg"}
        job_id = live.post("/api/jobs", json=body).json()["job_id"]
        assert source.started.wait(timeout=5)
        with _server(db_path, tmp_path):
            pass
        source.release.set()

        job = _wait_for(live, job_id, "completed")

    assert job["error"] is None


@pytest.mark.parametrize("state", ["empty", "new"])
def test_a_server_with_no_jobs_to_fail_starts(tmp_path: Path, state: str) -> None:
    db_path = ":memory:" if state == "new" else str(tmp_path / "db.sqlite3")

    with _server(db_path, tmp_path) as client:
        assert client.get("/api/health").status_code == 200
