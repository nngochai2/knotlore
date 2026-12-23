"""Two spellings of one folder are one source path (ADR-0025): a folder source
can't have a second Instance by respelling it. Exercised through the API and
`cli.py`."""

from __future__ import annotations

import json
import shutil
import sys
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

import cli
from app.jobs.store import connect
from app.main import create_app
from fakes_jobs import RecordingSink

CONFIG = Path(__file__).resolve().parent / "fixtures" / "obsidian_config.yml"
ADO_URL = "https://ado.example.test/DefaultCollection/Sample"


class _App:
    def __init__(self, tmp_path: Path, client: TestClient, db_path: str) -> None:
        self.tmp_path, self.client, self.db_path = tmp_path, client, db_path

    def post(self, path: str, source_type: str = "obsidian", sink: str = "dryrun") -> Any:
        body = {"source_type": source_type, "source_path": path, "sinks": [sink]}
        return self.client.post("/api/instances", json=body)

    def add(self, path: str, **kwargs: str) -> str:
        return self.post(path, **kwargs).json()["instance_id"]

    def patch(self, instance_id: str, **body: str) -> Any:
        return self.client.patch(f"/api/instances/{instance_id}", json=body)

    def get(self, instance_id: str) -> dict[str, Any]:
        return self.client.get(f"/api/instances/{instance_id}").json()

    def stored_twice(self, path: str) -> tuple[str, str]:
        """A pair an earlier version accepted: `path`, and `path` with a slash."""
        first = self.add(path)
        conn = connect(self.db_path)
        conn.execute(
            "INSERT INTO instances (id, name, source_type, source_path, sinks, created_at, updated_at) "
            "VALUES ('second', 'B', 'obsidian', ?, ?, 'z', 'z')",
            (path + "/", json.dumps(["dryrun"])),
        )
        conn.commit()
        return first, "second"

    def run(self, instance_id: str) -> str:
        job_id = self.client.post("/api/jobs", json={"instance_id": instance_id, "config_id": "cfg"}).json()[
            "job_id"
        ]
        deadline = time.monotonic() + 10
        while (status := self.client.get(f"/api/jobs/{job_id}").json()["status"]) in ("pending", "running"):
            assert time.monotonic() < deadline
            time.sleep(0.02)
        return status


@pytest.fixture
def app(tmp_path: Path) -> Iterator[_App]:
    db_path = str(tmp_path / "db.sqlite3")
    (tmp_path / "configs").mkdir()
    shutil.copy(CONFIG, tmp_path / "configs" / "cfg.yml")
    for name in ("vault", "other"):
        (tmp_path / name / "Project").mkdir(parents=True)
        (tmp_path / name / "Project" / "A.md").write_text("a", encoding="utf-8")
    sink = RecordingSink()
    sinks = {"dryrun": lambda: sink, "second": lambda: sink}
    fastapi = create_app(db_path=db_path, configs_dir=str(tmp_path / "configs"), sinks=sinks)
    with TestClient(fastapi) as client:
        yield _App(tmp_path, client, db_path)


def _spellings(tmp_path: Path) -> list[str]:
    return [f"{tmp_path}/vault/", f"{tmp_path}/./vault", f"{tmp_path}/other/../vault"]


@pytest.mark.parametrize("source_type", ["obsidian", "docx"])
def test_a_respelled_folder_cannot_be_added_again(app: _App, source_type: str) -> None:
    first = app.add(f"{app.tmp_path}/vault", source_type=source_type)

    for spelling in _spellings(app.tmp_path):
        resp = app.post(spelling, source_type=source_type)

        assert resp.status_code == 409, spelling
        assert resp.json()["detail"]["existing_instance_id"] == first
        assert "message" in resp.json()["detail"]


def test_a_relative_spelling_is_the_same_folder(app: _App, monkeypatch: pytest.MonkeyPatch) -> None:
    app.add(f"{app.tmp_path}/vault")
    monkeypatch.chdir(app.tmp_path)

    assert app.post("vault").status_code == 409


def test_another_instance_cannot_be_repointed_at_a_respelled_folder(app: _App) -> None:
    first = app.add(f"{app.tmp_path}/vault")
    mine = app.add(f"{app.tmp_path}/other")

    resp = app.patch(mine, name="Renamed", source_path=f"{app.tmp_path}/vault/")

    assert resp.status_code == 409
    assert resp.json()["detail"]["existing_instance_id"] == first
    assert app.get(mine)["source_path"] == f"{app.tmp_path}/other"
    assert app.get(mine)["name"] != "Renamed"


def test_an_instance_may_respell_its_own_folder(app: _App) -> None:
    mine = app.add(f"{app.tmp_path}/vault")

    resp = app.patch(mine, source_path=f"{app.tmp_path}/vault/")

    assert (resp.status_code, resp.json()["source_path"]) == (200, f"{app.tmp_path}/vault/")


def test_the_same_folder_into_another_sink_is_a_different_instance(app: _App) -> None:
    app.add(f"{app.tmp_path}/vault")

    assert app.post(f"{app.tmp_path}/vault/", sink="second").status_code == 201


def test_a_pair_already_stored_still_runs_renames_and_moves(app: _App) -> None:
    first, second = app.stored_twice(f"{app.tmp_path}/vault")

    assert (app.run(first), app.run(second)) == ("completed", "completed")
    assert app.patch(second, name="Still here").status_code == 200
    # Its own path, respelled, though the other has the folder too.
    assert app.patch(second, source_path=f"{app.tmp_path}/./vault").status_code == 200
    assert app.patch(second, source_path=f"{app.tmp_path}/other").status_code == 200
    # Adding a path that is stored names that very Instance.
    resp = app.post(f"{app.tmp_path}/vault")
    assert resp.json()["detail"]["existing_instance_id"] == first


def test_cli_reuses_the_instance_for_a_respelled_path(app: _App) -> None:
    first = app.add(f"{app.tmp_path}/vault")
    args = cli.parse_args(
        ["ingest", "--source", "obsidian", "--path", f"{app.tmp_path}/vault/", "--sink", "dryrun",
         "--config", str(CONFIG), "--db", app.db_path]
    )

    assert cli.run_ingest(args) == 0

    listed = app.client.get("/api/instances").json()["instances"]
    assert [i["id"] for i in listed] == [first]


def test_an_azure_devops_url_is_compared_as_typed(app: _App) -> None:
    assert app.post(ADO_URL, source_type="azure_devops").status_code == 201
    assert app.post(ADO_URL + "/", source_type="azure_devops").status_code == 201


def test_cli_does_not_resolve_a_stored_relative_path_in_its_own_working_folder(
    app: _App, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The server stored "vault" meaning its own folder of that name. `cli.py`,
    started elsewhere, must not take it for the one beside itself: the run would
    remove that Instance's documents."""
    theirs = app.add("vault")
    monkeypatch.chdir(app.tmp_path)
    args = cli.parse_args(
        ["ingest", "--source", "obsidian", "--path", f"{app.tmp_path}/vault", "--sink", "dryrun",
         "--config", str(CONFIG), "--db", app.db_path]
    )

    assert cli.run_ingest(args) == 0

    listed = app.client.get("/api/instances").json()["instances"]
    assert sorted(i["source_path"] for i in listed) == sorted(["vault", f"{app.tmp_path}/vault"])
    assert theirs in [i["id"] for i in listed]


def test_a_doubled_leading_slash_is_the_same_folder(app: _App) -> None:
    app.add(f"{app.tmp_path}/vault")

    assert app.post(f"/{app.tmp_path}/vault").status_code == 409


def test_dot_dot_after_a_symlink_is_not_taken_at_its_word(app: _App) -> None:
    """`link/../vault` reads as `vault` beside the link, but the file system
    follows the link first and lands somewhere else."""
    root = app.tmp_path
    (root / "elsewhere" / "sub").mkdir(parents=True)
    (root / "elsewhere" / "vault" / "Project").mkdir(parents=True)
    (root / "link").symlink_to(root / "elsewhere" / "sub")
    theirs = app.add(f"{root}/vault")
    other = f"{root}/link/../vault"
    args = cli.parse_args(
        ["ingest", "--source", "obsidian", "--path", other, "--sink", "dryrun",
         "--config", str(CONFIG), "--db", app.db_path]
    )

    assert cli.run_ingest(args) == 0

    listed = app.client.get("/api/instances").json()["instances"]
    assert {i["source_path"] for i in listed} == {f"{root}/vault", other}
    assert theirs in [i["id"] for i in listed]
