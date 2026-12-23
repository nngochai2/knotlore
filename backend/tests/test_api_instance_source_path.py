"""`PATCH /instances/{id}` with `source_path` (#125): an Instance follows its
folder when that moves, keeping its id, history and hash rows. Exercised
through `app.main.create_app`."""

from __future__ import annotations

import shutil
import sqlite3
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.db.neo4j_client import get_driver
from app.jobs.store import JobStore, connect, now_iso
from app.main import create_app
from app.pipeline.registry import SINKS, SOURCES
from fakes_jobs import ControllableSource, RecordingSink, doc

OBSIDIAN_CONFIG = Path(__file__).resolve().parent / "fixtures" / "obsidian_config.yml"


class _App:
    def __init__(self, tmp_path: Path, **kwargs: Any) -> None:
        self.tmp_path = tmp_path
        self.db_path = str(tmp_path / "db.sqlite3")
        self.sink = RecordingSink()
        configs = tmp_path / "configs"
        configs.mkdir(exist_ok=True)
        shutil.copy(OBSIDIAN_CONFIG, configs / "cfg.yml")
        kwargs.setdefault("sinks", {"dryrun": lambda: self.sink})
        self.app = create_app(db_path=self.db_path, configs_dir=str(configs), **kwargs)

    @contextmanager
    def client(self) -> Iterator[TestClient]:
        with TestClient(self.app) as client:
            yield client


def _vault(root: Path, notes: dict[str, str]) -> str:
    (root / "Project").mkdir(parents=True)
    for name, body in notes.items():
        (root / "Project" / name).write_text(body, encoding="utf-8")
    return str(root)


def _create(client: TestClient, path: str, source_type: str = "obsidian", sink: str = "dryrun") -> str:
    body = {"name": "Notes", "source_type": source_type, "source_path": path, "sinks": [sink]}
    return client.post("/api/instances", json=body).json()["instance_id"]


def _start(client: TestClient, instance_id: str) -> str:
    return client.post("/api/jobs", json={"instance_id": instance_id, "config_id": "cfg"}).json()["job_id"]


def _finish(client: TestClient, job_id: str) -> list[str]:
    deadline = time.monotonic() + 10
    while True:
        job = client.get(f"/api/jobs/{job_id}").json()
        if job["status"] in ("completed", "failed", "cancelled"):
            assert job["status"] == "completed", job["error"]
            return sorted(s["outcome"] for s in job["doc_statuses"])
        assert time.monotonic() < deadline, job
        time.sleep(0.02)


def _get(client: TestClient, instance_id: str) -> dict[str, Any]:
    return client.get(f"/api/instances/{instance_id}").json()


def test_a_moved_folder_is_skipped_in_full_and_keeps_its_history(tmp_path: Path) -> None:
    app = _App(tmp_path)
    old = _vault(tmp_path / "old", {"A.md": "See [[B]].", "B.md": "b"})
    with app.client() as client:
        instance_id = _create(client, old)
        _finish(client, _start(client, instance_id))
        new = str(tmp_path / "new")
        Path(old).rename(new)
        app.sink.writes.clear()
        app.sink.deletes.clear()

        resp = client.patch(f"/api/instances/{instance_id}", json={"source_path": new})

        assert resp.status_code == 200
        assert resp.json() == _get(client, instance_id)
        assert (resp.json()["source_path"], resp.json()["name"]) == (new, "Notes")
        assert _finish(client, _start(client, instance_id)) == ["skipped", "skipped"]
        assert (app.sink.writes, app.sink.deletes) == ([], [])
        history = client.get("/api/jobs", params={"instance_id": instance_id}).json()
        assert history["total"] == 2


def test_documents_missing_from_the_new_folder_are_removed_on_the_next_run(tmp_path: Path) -> None:
    app = _App(tmp_path)
    old = _vault(tmp_path / "old", {"A.md": "a", "B.md": "b"})
    new = _vault(tmp_path / "new", {"A.md": "a"})
    with app.client() as client:
        instance_id = _create(client, old)
        _finish(client, _start(client, instance_id))
        app.sink.deletes.clear()

        client.patch(f"/api/instances/{instance_id}", json={"source_path": new})

        assert app.sink.deletes == []  # nothing is written until the run
        assert _finish(client, _start(client, instance_id)) == ["removed", "skipped"]


@pytest.mark.neo4j
@pytest.mark.usefixtures("live_neo4j")
def test_a_moved_folder_keeps_its_links_in_the_graph(tmp_path: Path) -> None:
    def graph() -> list[tuple[str, str, str]]:
        with get_driver().session() as session:
            rows = session.run(
                "MATCH (a)-[r]->(b) RETURN a.id AS a, type(r) AS t, b.id AS b ORDER BY a, t, b"
            )
            return [(row["a"], row["t"], row["b"]) for row in rows]

    app = _App(tmp_path, sources={"obsidian": SOURCES["obsidian"]}, sinks=SINKS)
    old = _vault(tmp_path / "old", {"A.md": "See [[B]].", "B.md": "b"})
    with app.client() as client:
        instance_id = _create(client, old, sink="neo4j")
        _finish(client, _start(client, instance_id))
        before = graph()
        assert len(before) == 1
        Path(old).rename(tmp_path / "new")

        client.patch(f"/api/instances/{instance_id}", json={"source_path": str(tmp_path / "new")})
        _finish(client, _start(client, instance_id))

        assert graph() == before


def test_another_instances_folder_is_a_conflict_and_changes_nothing(tmp_path: Path) -> None:
    app = _App(tmp_path)
    with app.client() as client:
        mine, theirs = _create(client, "/mine"), _create(client, "/theirs")

        resp = client.patch(
            f"/api/instances/{mine}", json={"name": "Renamed", "source_path": "/theirs"}
        )

        assert resp.status_code == 409
        assert resp.json()["detail"]["existing_instance_id"] == theirs
        assert "message" in resp.json()["detail"]
        assert (_get(client, mine)["source_path"], _get(client, mine)["name"]) == ("/mine", "Notes")


def test_the_path_cannot_change_while_a_job_is_running(tmp_path: Path) -> None:
    source = ControllableSource([doc("a")])
    app = _App(tmp_path, sources={"obsidian": (lambda config: source, lambda path: None)})
    with app.client() as client:
        instance_id = _create(client, "/old")
        job_id = _start(client, instance_id)
        assert source.started.wait(timeout=5)
        try:
            busy = client.patch(f"/api/instances/{instance_id}", json={"source_path": "/new"})
            renamed = client.patch(f"/api/instances/{instance_id}", json={"name": "Still fine"})
            path_during = _get(client, instance_id)["source_path"]
        finally:
            source.release.set()
        _finish(client, job_id)

        assert (busy.status_code, renamed.status_code, path_during) == (409, 200, "/old")
        after = client.patch(f"/api/instances/{instance_id}", json={"source_path": "/new"})
        assert after.status_code == 200


def test_a_job_left_running_by_a_stopped_server_does_not_block(tmp_path: Path) -> None:
    """Nothing is running it, and nothing will ever finish it."""
    app = _App(tmp_path)
    with app.client() as client:
        instance_id = _create(client, "/old")
        jobs = JobStore(connect(app.db_path))
        jobs.create_job("stale", instance_id, "obsidian", "/old", ["dryrun"], "cfg", now_iso())
        jobs.mark_running("stale", now_iso())

        resp = client.patch(f"/api/instances/{instance_id}", json={"source_path": "/new"})

        assert resp.status_code == 200


def test_an_azure_devops_path_cannot_be_changed(tmp_path: Path) -> None:
    app = _App(tmp_path)
    url = "https://ado.example.test/DefaultCollection/Sample"
    with app.client() as client:
        instance_id = _create(client, url, source_type="azure_devops")

        resp = client.patch(f"/api/instances/{instance_id}", json={"source_path": url + "2"})

        assert resp.status_code == 422
        assert _get(client, instance_id)["source_path"] == url


@pytest.mark.parametrize("body", [{}, {"name": None}, {"source_path": ""}, {"source_path": "  "}])
def test_a_change_needs_a_name_or_a_path(tmp_path: Path, body: dict[str, str | None]) -> None:
    """A blank path would read as the server's own working folder."""
    app = _App(tmp_path)
    with app.client() as client:
        instance_id = _create(client, "/old")

        resp = client.patch(f"/api/instances/{instance_id}", json=body)

        assert resp.status_code == 422
        assert _get(client, instance_id)["source_path"] == "/old"


def test_an_unknown_instance_is_not_found(tmp_path: Path) -> None:
    with _App(tmp_path).client() as client:
        resp = client.patch("/api/instances/nope", json={"source_path": "/new"})

    assert resp.status_code == 404


def test_a_job_that_cannot_be_marked_running_fails_and_does_not_block(tmp_path: Path) -> None:
    """For example, the database is locked when the job starts."""
    app = _App(tmp_path, sources={"obsidian": (lambda config: ControllableSource([]), lambda path: None)})
    with app.client() as client:
        instance_id = _create(client, "/old")
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(JobStore, "mark_running", _locked)
            job_id = _start(client, instance_id)
            deadline = time.monotonic() + 5
            while client.get(f"/api/jobs/{job_id}").json()["status"] != "failed":
                assert time.monotonic() < deadline, client.get(f"/api/jobs/{job_id}").json()
                time.sleep(0.02)

        resp = client.patch(f"/api/instances/{instance_id}", json={"source_path": "/new"})

        assert resp.status_code == 200


def _locked(*args: object) -> None:
    raise sqlite3.OperationalError("database is locked")
