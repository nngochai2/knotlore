"""Folders in the Docker quickstart (#139): the backend says whether it runs in
Docker and what it can see there, an empty folder fails a run unless the run
allows it, and a duplicate folder names the Instance that has it."""

from __future__ import annotations

import sqlite3
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from fastapi.testclient import TestClient

from app.jobs.store import JobStore, connect
from app.main import create_app
from app.runtime import DockerRuntime, docker_runtime
from fakes_jobs import RecordingSink, ScriptedSource, doc, write_configs

_DOCKER_ENV = {
    "KNOTLORE_IN_CONTAINER": "1",
    "KNOTLORE_SAMPLE_DIR": "/app/sample",
    "KNOTLORE_SOURCES_DIR": "/sources",
    "KNOTLORE_SOURCES_HOST": "./sources",
}


@contextmanager
def _client(source: ScriptedSource | None = None, env: dict[str, str] | None = None) -> Iterator[TestClient]:
    source = source or ScriptedSource([])
    with tempfile.TemporaryDirectory() as configs_dir:
        write_configs(configs_dir, "cfg")
        app = create_app(
            db_path=":memory:",
            configs_dir=configs_dir,
            sources={"fake": (lambda config: source, lambda path: None)},  # type: ignore[dict-item]
            sinks={"dryrun": RecordingSink},
            plugin_dirs=[],
            env=env or {},
        )
        with TestClient(app) as client:
            yield client


def _poll(client: TestClient, job_id: str) -> dict:
    deadline = time.monotonic() + 5
    while True:
        body = client.get(f"/api/jobs/{job_id}").json()
        if body["status"] in ("completed", "failed", "cancelled"):
            return body
        assert time.monotonic() < deadline, body
        time.sleep(0.02)


def test_docker_runtime_reads_the_environment() -> None:
    assert docker_runtime({}) is None
    assert docker_runtime(_DOCKER_ENV) == DockerRuntime(
        sources_path="/sources", sources_host="./sources", sample_path="/app/sample"
    )
    # An image run without the compose file's mount.
    assert docker_runtime({"KNOTLORE_IN_CONTAINER": "1"}) == DockerRuntime(
        sources_path=None, sources_host=None, sample_path=None
    )


def test_runtime_outside_docker() -> None:
    with _client() as client:
        assert client.get("/api/runtime").json() == {"docker": None}


def test_runtime_in_docker_names_the_mount_and_its_setting() -> None:
    with _client(env=_DOCKER_ENV) as client:
        assert client.get("/api/runtime").json() == {
            "docker": {
                "sources_path": "/sources",
                "sources_host": "./sources",
                "sources_setting": "KNOTLORE_SOURCES",
                "sample_path": "/app/sample",
            }
        }


def test_a_job_can_allow_an_empty_source() -> None:
    source = ScriptedSource([doc("a")])
    with _client(source) as client:
        instance_id = client.post(
            "/api/instances", json={"source_type": "fake", "source_path": "/vault", "sinks": ["dryrun"]}
        ).json()["instance_id"]

        def run(**extra: object) -> dict:
            created = client.post("/api/jobs", json={"instance_id": instance_id, "config_id": "cfg", **extra})
            assert created.status_code == 201, created.text
            return _poll(client, created.json()["job_id"])

        first = run()
        assert first["status"] == "completed" and first["error_code"] is None
        source._docs = []

        refused = run()
        assert refused["status"] == "failed"
        assert refused["error_code"] == "empty_source"
        assert refused["doc_statuses"] == []

        allowed = run(allow_empty_source=True)
        assert allowed["status"] == "completed"
        assert [d["outcome"] for d in allowed["doc_statuses"]] == ["removed"]


def test_a_duplicate_folder_names_its_instance_and_points_to_change_folder() -> None:
    with _client() as client:
        body = {"name": "My vault", "source_type": "fake", "source_path": "/home/you/MyVault", "sinks": ["dryrun"]}
        existing = client.post("/api/instances", json=body).json()["instance_id"]

        resp = client.post("/api/instances", json={**body, "name": None})

    assert resp.status_code == 409
    detail = resp.json()["detail"]
    assert detail["existing_instance_id"] == existing
    assert "'My vault'" in detail["message"]
    assert "Change folder" in detail["message"]


def test_an_older_database_gets_the_error_code_column(tmp_path: Path) -> None:
    db = tmp_path / "old.sqlite3"
    old = sqlite3.connect(db)
    old.executescript(
        """
        CREATE TABLE jobs (
            id TEXT PRIMARY KEY, instance_id TEXT NOT NULL, source_type TEXT NOT NULL,
            source_path TEXT NOT NULL, sinks TEXT NOT NULL, config_id TEXT NOT NULL,
            status TEXT NOT NULL, progress REAL NOT NULL DEFAULT 0.0, result TEXT, error TEXT,
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        );
        INSERT INTO jobs VALUES ('j', 'i', 'fake', '/v', '[]', 'cfg', 'failed', 0.0, NULL, 'boom', 't', 't');
        """
    )
    old.commit()
    old.close()

    conn = connect(str(db))
    connect(str(db))  # a second open finds it there already

    job = JobStore(conn).get_job("j")
    assert job is not None and job.error == "boom" and job.error_code is None
