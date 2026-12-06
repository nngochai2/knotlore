"""Seeding the sample project on first start (ADR-0040).

With `seed_sample` on and an empty Instance catalog, startup copies the
sample's configs into the configs store, creates one Instance per sample
source and starts one job for each, so the seeded Instances look and re-run
like any other. The real source adapters run against the real sample files;
only the sink is fake, so no Neo4j is needed here (`test_seed_graph.py`
checks what the real sink writes from the same `SAMPLE_SOURCES`).
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from fastapi.testclient import TestClient

from app.main import create_app
from app.sample import SAMPLE_SOURCES
from fakes_jobs import RecordingSink


@contextmanager
def _client(tmp_path: Path, *, seed: bool) -> Iterator[TestClient]:
    app = create_app(
        db_path=str(tmp_path / "knotlore.sqlite3"),
        configs_dir=str(tmp_path / "configs"),
        sinks={"neo4j": lambda: RecordingSink()},
        plugin_dirs=[],
        data_dir=str(tmp_path / "data"),
        seed_sample=seed,
        env={},
    )
    with TestClient(app) as client:
        yield client


def _wait_for_jobs(client: TestClient, timeout: float = 30.0) -> list[dict]:
    deadline = time.monotonic() + timeout
    while True:
        jobs = client.get("/api/jobs").json()["jobs"]
        if jobs and all(j["status"] in ("completed", "failed", "cancelled") for j in jobs):
            return jobs
        if time.monotonic() > deadline:
            raise AssertionError(f"seeded jobs never finished: {jobs}")
        time.sleep(0.05)


def test_first_start_seeds_one_instance_and_job_per_sample_source(tmp_path: Path) -> None:
    with _client(tmp_path, seed=True) as client:
        jobs = _wait_for_jobs(client)
        instances = client.get("/api/instances").json()["instances"]
        config_ids = {c["id"] for c in client.get("/api/configs").json()["configs"]}

    assert sorted(i["name"] for i in instances) == sorted(s.name for s in SAMPLE_SOURCES)
    assert all(i["sinks"] == ["neo4j"] for i in instances)
    assert config_ids >= {s.config_id for s in SAMPLE_SOURCES}

    assert len(jobs) == len(SAMPLE_SOURCES)
    for job in jobs:
        assert job["status"] == "completed", job
        assert job["doc_statuses"], job
        assert not [d for d in job["doc_statuses"] if d["outcome"] == "failed"], job
    assert sorted(j["config_id"] for j in jobs) == sorted(s.config_id for s in SAMPLE_SOURCES)


def test_a_seeded_instance_reruns_from_its_config_id(tmp_path: Path) -> None:
    """What the UI's "Run" does with a seeded Instance: post its last config id."""
    with _client(tmp_path, seed=True) as client:
        _wait_for_jobs(client)
        instance = client.get("/api/instances").json()["instances"][0]
        resp = client.post(
            "/api/jobs", json={"instance_id": instance["id"], "config_id": instance["last_config_id"]}
        )
        assert resp.status_code == 201
        jobs = _wait_for_jobs(client)

    rerun = next(j for j in jobs if j["id"] == resp.json()["job_id"])
    assert rerun["status"] == "completed", rerun


def test_restart_does_not_reseed(tmp_path: Path) -> None:
    with _client(tmp_path, seed=True) as client:
        _wait_for_jobs(client)

    with _client(tmp_path, seed=True) as client:
        instances = client.get("/api/instances").json()["instances"]
        jobs = client.get("/api/jobs").json()["jobs"]

    assert len(instances) == len(SAMPLE_SOURCES)
    assert len(jobs) == len(SAMPLE_SOURCES)


def test_existing_instances_block_the_seed(tmp_path: Path) -> None:
    with _client(tmp_path, seed=False) as client:
        client.post(
            "/api/instances", json={"name": "Mine", "source_type": "docx", "source_path": "/x", "sinks": ["neo4j"]}
        )

    with _client(tmp_path, seed=True) as client:
        names = [i["name"] for i in client.get("/api/instances").json()["instances"]]
        jobs = client.get("/api/jobs").json()["jobs"]

    assert names == ["Mine"]
    assert jobs == []


def test_no_seed_without_the_flag(tmp_path: Path) -> None:
    with _client(tmp_path, seed=False) as client:
        assert client.get("/api/instances").json()["instances"] == []
        assert client.get("/api/jobs").json()["jobs"] == []


def test_a_broken_sample_seeds_nothing_and_the_backend_still_starts(tmp_path: Path) -> None:
    """A missing config fails the seed before any Instance exists, so the
    catalog stays empty and the next start tries again."""
    app = create_app(
        db_path=str(tmp_path / "knotlore.sqlite3"),
        configs_dir=str(tmp_path / "configs"),
        sinks={"neo4j": lambda: RecordingSink()},
        plugin_dirs=[],
        data_dir=str(tmp_path / "data"),
        seed_sample=True,
        sample_dir=str(tmp_path / "no-such-sample"),
        env={},
    )
    with TestClient(app) as client:
        assert client.get("/api/health").status_code == 200
        assert client.get("/api/instances").json()["instances"] == []
