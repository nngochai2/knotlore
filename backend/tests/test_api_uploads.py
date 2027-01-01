"""Uploading, replacing, removing and restoring Word files through the API
(#212), with the real docx adapter and a sink that records instead of Neo4j."""

from __future__ import annotations

import asyncio
import errno
import sqlite3
import threading
import time
import unicodedata
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.jobs.store import HashStore, connect
from app.main import create_app
from app.pipeline.registry import SOURCES
from app.uploads import store as store_module
from app.uploads.service import Timing
from app.uploads.store import UploadStore
from fakes_jobs import RecordingSink
from word_files import word_bytes

HEADER = {"X-Knotlore-Request": "test"}
RULES = (Path(__file__).parent / "fixtures" / "br_requirements.yml").read_text(encoding="utf-8")
QUICK = Timing(quiet=0.05, max_wait=5.0, idle=5.0, poll=0.01)


class Server:
    def __init__(self, tmp_path: Path, env: dict[str, str] | None = None, timing: Timing = QUICK) -> None:
        self.tmp = tmp_path
        self.data = tmp_path / "data"
        self.configs = tmp_path / "configs"
        self.configs.mkdir(exist_ok=True)
        (self.configs / "rules.yml").write_text(RULES, encoding="utf-8")
        self.sink = RecordingSink()
        self.now = datetime.now(UTC)
        self.env = env or {}
        self.timing = timing
        self.client: TestClient

    def app(self) -> FastAPI:
        return create_app(
            db_path=str(self.tmp / "db.sqlite3"),
            configs_dir=str(self.configs),
            data_dir=str(self.data),
            sources={"docx": SOURCES["docx"]},
            sinks={"dryrun": lambda: self.sink},
            env=self.env,
            upload_timing=self.timing,
            upload_clock=lambda: self.now,
        )

    @contextmanager
    def running(self) -> Iterator[TestClient]:
        with TestClient(self.app()) as client:
            self.client = client
            yield client

    # --- what a person does ---------------------------------------------

    def create(self, name: str = "Specs") -> str:
        resp = self.client.post(
            "/api/instances",
            json={"source_type": "docx", "sinks": ["dryrun"], "uploads": True, "name": name},
            headers=HEADER,
        )
        assert resp.status_code == 201, resp.text
        return resp.json()["instance_id"]

    def put(self, source: str, name: str, content: bytes | None = None, **params: Any) -> Any:
        return self.client.put(
            f"/api/instances/{source}/files",
            params={"name": name, **params},
            content=word_bytes() if content is None else content,
            headers=HEADER,
        )

    def upload(self, source: str, name: str, content: bytes | None = None, **params: Any) -> str:
        resp = self.put(source, name, content, **params)
        assert resp.status_code == 201, resp.text
        return resp.json()["file_id"]

    def remove(self, source: str, file_id: str) -> Any:
        return self.client.delete(f"/api/instances/{source}/files/{file_id}", headers=HEADER)

    def restore(self, source: str, file_id: str, **params: Any) -> Any:
        return self.client.post(
            f"/api/instances/{source}/files/{file_id}/restore", params=params, headers=HEADER
        )

    def documents(self, source: str) -> dict[str, str]:
        body = self.client.get(f"/api/instances/{source}/documents").json()
        return {d["label"]: d["state"] for d in body["documents"]}

    def removed(self, source: str) -> list[dict[str, Any]]:
        return self.client.get(f"/api/instances/{source}/files/removed").json()["files"]

    def jobs(self, source: str) -> list[dict[str, Any]]:
        return self.client.get("/api/jobs", params={"instance_id": source}).json()["jobs"]

    # --- runs -------------------------------------------------------------

    def settle(self, source: str, timeout: float = 10.0) -> list[dict[str, Any]]:
        """Waits until nothing is unread or running, and returns the jobs."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            state = self.client.get(f"/api/instances/{source}/uploads").json()
            jobs = self.jobs(source)
            running = any(j["status"] in ("pending", "running") for j in jobs)
            failed = bool(jobs) and jobs[0]["status"] == "failed"
            if not running and (not state["unread"] or state["rules"] != "ok" or failed):
                return jobs
            time.sleep(0.02)
        raise AssertionError(f"never settled: {self.jobs(source)}")

    def run(self, source: str, **body: Any) -> dict[str, Any]:
        """"Run again" by hand."""
        resp = self.client.post("/api/jobs", json={"instance_id": source, "config_id": "rules", **body})
        assert resp.status_code == 201, resp.text
        job_id = resp.json()["job_id"]
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            job = self.client.get(f"/api/jobs/{job_id}").json()
            if job["status"] in ("completed", "failed", "cancelled"):
                return job
            time.sleep(0.02)
        raise AssertionError("never finished")

    def with_rules(self, name: str = "Specs") -> tuple[str, str]:
        """An upload source that has run once, with one file in it."""
        source = self.create(name)
        file_id = self.upload(source, "First.docx")
        assert self.run(source)["status"] == "completed"
        return source, file_id


def outcomes(job: dict[str, Any]) -> dict[str, str]:
    return {s["label"]: s["outcome"] for s in job["doc_statuses"]}


@pytest.fixture
def server(tmp_path: Path) -> Iterator[Server]:
    server = Server(tmp_path)
    with server.running():
        yield server


def test_a_first_upload_waits_for_rules(server):
    source = server.create()

    resp = server.put(source, "Spec.docx")

    assert resp.status_code == 201
    assert resp.json()["rules"] == "none"
    time.sleep(0.2)
    assert server.jobs(source) == []
    assert server.documents(source) == {"Spec.docx": "waiting"}
    assert server.client.get(f"/api/instances/{source}").json()["uploads"] is True


def test_uploads_are_read_straight_away_and_together(server):
    source, _ = server.with_rules()
    # Long enough that a busy machine sends the second file within it.
    server.client.app.state.uploads.timing = replace(QUICK, quiet=1.0)

    server.upload(source, "Second.docx", word_bytes(("BR-002", "Two.")))
    server.upload(source, "Third.docx", word_bytes(("BR-003", "Three.")))
    jobs = server.settle(source)

    assert len(jobs) == 2
    assert outcomes(jobs[0]) == {"First.docx": "skipped", "Second.docx": "updated", "Third.docx": "updated"}
    assert server.documents(source) == {"First.docx": "read", "Second.docx": "read", "Third.docx": "read"}


def test_the_names_in_use_are_listed(server):
    source, _ = server.with_rules()
    server.upload(source, "Second.docx", word_bytes(("BR-002", "Two.")))

    assert server.client.get(f"/api/instances/{source}/uploads").json()["names"] == ["First.docx", "Second.docx"]


def test_a_name_in_use_is_replaced_only_when_asked(server):
    source, _ = server.with_rules()
    before = server.documents(source)

    refused = server.put(source, "FIRST.docx", word_bytes(("BR-009", "New.")))

    assert refused.status_code == 409
    assert "First.docx" in refused.json()["detail"]
    assert server.removed(source) == []
    assert server.documents(source) == before

    server.upload(source, "FIRST.docx", word_bytes(("BR-009", "New.")), replace=True)
    jobs = server.settle(source)

    # The stored spelling stays, so it is the same document.
    assert outcomes(jobs[0]) == {"First.docx": "updated"}
    assert [(f["name"], f["why"], f["name_in_use"]) for f in server.removed(source)] == [
        ("First.docx", "replaced", True)
    ]


def test_a_removed_file_leaves_the_graph_and_can_be_restored(server):
    source, first = server.with_rules()
    server.upload(source, "Second.docx", word_bytes(("BR-002", "Two.")))
    server.settle(source)
    ids = {s["label"]: s["doc_id"] for s in server.jobs(source)[0]["doc_statuses"]}

    assert server.remove(source, first).status_code == 204
    jobs = server.settle(source)

    assert outcomes(jobs[0])["First.docx"] == "removed"
    assert ids["First.docx"] in server.sink.deletes
    assert server.documents(source) == {"Second.docx": "read"}
    [removed] = server.removed(source)
    assert (removed["name"], removed["why"], removed["still_in_graph"]) == ("First.docx", "removed", False)

    assert server.restore(source, first).status_code == 204
    jobs = server.settle(source)

    assert {s["label"]: s["doc_id"] for s in jobs[0]["doc_statuses"]}["First.docx"] == ids["First.docx"]
    assert server.removed(source) == []


def test_removing_the_last_document_empties_the_source(server):
    source, first = server.with_rules()

    server.remove(source, first)
    jobs = server.settle(source)

    assert jobs[0]["status"] == "completed"
    assert outcomes(jobs[0]) == {"First.docx": "removed"}
    assert server.documents(source) == {}


def test_uploading_a_removed_name_again_is_the_same_document(server):
    source, first = server.with_rules()
    doc_id = server.jobs(source)[0]["doc_statuses"][0]["doc_id"]
    server.remove(source, first)
    server.settle(source)

    server.upload(source, "first.docx")
    jobs = server.settle(source)

    assert jobs[0]["doc_statuses"][0]["doc_id"] == doc_id
    assert server.documents(source) == {"First.docx": "read"}


def test_restoring_onto_a_name_in_use_asks_first(server):
    source, first = server.with_rules()
    server.upload(source, "First.docx", word_bytes(("BR-002", "Two.")), replace=True)

    assert server.restore(source, first).status_code == 409
    assert server.restore(source, first, replace=True).status_code == 204
    server.settle(source)

    assert [f["why"] for f in server.removed(source)] == ["replaced"]


def test_removed_files_are_deleted_for_good_after_thirty_days(server):
    source, first = server.with_rules()
    server.remove(source, first)
    server.settle(source)
    kept = server.data / "uploads-removed" / f"{first}.docx"
    assert kept.is_file()

    server.now += timedelta(days=30, seconds=1)

    assert server.removed(source) == []
    assert server.restore(source, first).status_code == 404
    with server.running():
        assert not kept.exists()


def test_vietnamese_names_work_however_they_are_sent(server):
    source = server.create()

    server.upload(source, unicodedata.normalize("NFD", "Đặc tả thanh toán.docx"))

    name = unicodedata.normalize("NFC", "Đặc tả thanh toán.docx")
    assert server.documents(source) == {name: "waiting"}
    assert (server.data / "uploads" / source / name).is_file()


# --- refusals ----------------------------------------------------------------


def leftovers(server: Server) -> list[Path]:
    staging = server.data / "uploads-staging"
    return list(staging.iterdir()) if staging.is_dir() else []


@pytest.mark.parametrize(
    "name, content, status",
    [
        ("../escape.docx", None, 422),
        ("~$Spec.docx", None, 422),
        ("Spec.pdf", None, 422),
        ("Spec.docx", b"not a zip", 422),
        ("Spec.docx", b"x" * (2 * 1024 * 1024), 413),
    ],
)
def test_a_refused_upload_leaves_nothing(tmp_path, name, content, status):
    server = Server(tmp_path, env={"KNOTLORE_UPLOAD_MAX_FILE_MB": "1"})
    with server.running():
        source = server.create()

        resp = server.put(source, name, content)

        assert resp.status_code == status, resp.text
        assert str(tmp_path) not in resp.json()["detail"]
        assert server.documents(source) == {}
        assert leftovers(server) == []
        assert list((server.data / "uploads" / source).iterdir()) == []


def test_the_total_includes_removed_files_and_names_the_setting(tmp_path):
    server = Server(tmp_path, env={"KNOTLORE_UPLOAD_MAX_TOTAL_MB": "1"})
    content = word_bytes(paragraph="x")
    with server.running():
        source = server.create()
        count = 1024 * 1024 // len(content)
        for n in range(count):
            file_id = server.upload(source, f"{n}.docx", content)
        server.remove(source, file_id)

        resp = server.put(source, "one more.docx", content)

        assert resp.status_code == 413
        assert "KNOTLORE_UPLOAD_MAX_TOTAL_MB" in resp.json()["detail"]


@pytest.mark.parametrize("method", ["put", "delete", "restore", "create", "delete_source"])
def test_changes_need_the_header(server, method):
    source, first = server.with_rules()
    client, url = server.client, f"/api/instances/{source}"
    calls = {
        "put": lambda: client.put(f"{url}/files", params={"name": "a.docx"}, content=word_bytes()),
        "delete": lambda: client.delete(f"{url}/files/{first}"),
        "restore": lambda: client.post(f"{url}/files/{first}/restore"),
        "create": lambda: client.post(
            "/api/instances", json={"source_type": "docx", "sinks": ["dryrun"], "uploads": True}
        ),
        "delete_source": lambda: client.delete(url),
    }

    assert calls[method]().status_code == 403
    assert server.documents(source) == {"First.docx": "read"}


def test_a_mounted_folder_s_documents_can_t_be_changed(server, tmp_path):
    folder = tmp_path / "mounted"
    folder.mkdir()
    (folder / "Spec.docx").write_bytes(word_bytes())
    source = server.client.post(
        "/api/instances", json={"source_type": "docx", "source_path": str(folder), "sinks": ["dryrun"]}
    ).json()["instance_id"]

    assert server.put(source, "Other.docx").status_code == 422
    assert server.remove(source, "anything").status_code == 422
    assert server.restore(source, "anything").status_code == 422
    assert [p.name for p in folder.iterdir()] == ["Spec.docx"]
    assert server.client.get(f"/api/instances/{source}").json()["uploads"] is False
    # Deleting it needs no header, as before.
    assert server.client.delete(f"/api/instances/{source}").status_code == 204


# The data folder itself, and what holds it, would be read through to the uploads.
@pytest.mark.parametrize(
    "inside", ["uploads", "uploads/{source}", "uploads-removed", "x/../uploads/{source}", "", ".."]
)
def test_no_other_source_may_read_the_uploaded_files(server, tmp_path, inside):
    source = server.create()
    (server.data / "x").mkdir()
    (server.data / "uploads-removed").mkdir()
    path = f"{server.data}/{inside.format(source=source)}"
    mounted = tmp_path / "mounted"
    mounted.mkdir()

    created = server.client.post(
        "/api/instances", json={"source_type": "docx", "source_path": path, "sinks": ["dryrun"]}
    )
    other = server.client.post(
        "/api/instances", json={"source_type": "docx", "source_path": str(mounted), "sinks": ["dryrun"]}
    ).json()["instance_id"]
    moved = server.client.patch(f"/api/instances/{other}", json={"source_path": path})

    assert created.status_code == 422
    assert moved.status_code == 422


def test_an_upload_source_has_no_folder_to_change(server, tmp_path):
    source = server.create()

    resp = server.client.patch(f"/api/instances/{source}", json={"source_path": str(tmp_path)})

    assert resp.status_code == 422


# --- lost files are not removals ----------------------------------------------


def lose_everything(server: Server, source: str) -> None:
    for path in (server.data / "uploads" / source).iterdir():
        path.unlink()


def lose_one(server: Server, source: str) -> None:
    (server.data / "uploads" / source / "Second.docx").unlink()


def lose_the_folder(server: Server, source: str) -> None:
    lose_everything(server, source)
    (server.data / "uploads" / source).rmdir()


@pytest.mark.parametrize(
    "lose, code",
    [(lose_everything, "files_missing"), (lose_one, "files_missing"), (lose_the_folder, "source_not_found")],
)
def test_a_run_removes_nothing_when_files_are_lost(server, lose, code):
    source, _ = server.with_rules()
    server.upload(source, "Second.docx", word_bytes(("BR-002", "Two.")))
    server.settle(source)
    server.sink.deletes.clear()

    lose(server, source)
    job = server.run(source, allow_empty_source=True)

    assert (job["status"], job["error_code"]) == ("failed", code)
    assert str(server.tmp) not in job["error"]
    assert server.sink.deletes == []
    # Nor does starting the server.
    with server.running():
        server.settle(source)
        assert server.sink.deletes == []


def test_a_missing_file_is_shown_and_can_be_removed_on_purpose(server):
    source, _ = server.with_rules()
    second = server.upload(source, "Second.docx", word_bytes(("BR-002", "Two.")))
    server.settle(source)
    lose_one(server, source)

    assert server.documents(source)["Second.docx"] == "failed"
    assert server.remove(source, second).status_code == 204
    jobs = server.settle(source)

    assert outcomes(jobs[0]) == {"First.docx": "skipped", "Second.docx": "removed"}
    assert server.removed(source) == []


def test_a_database_older_than_the_folder_takes_the_newer_files_in(server):
    source, _ = server.with_rules()
    folder = server.data / "uploads" / source
    (folder / "Newer.docx").write_bytes(word_bytes(("BR-002", "Two.")))
    (folder / "sub").mkdir()
    (folder / "sub" / "Deep.docx").write_bytes(word_bytes())
    (folder / "CON.notes").write_bytes(b"x")

    job = server.run(source)

    assert outcomes(job) == {"First.docx": "skipped", "Newer.docx": "updated"}
    assert server.documents(source) == {"First.docx": "read", "Newer.docx": "read"}


# --- when runs happen ----------------------------------------------------------


def test_changed_rules_are_said_before_they_are_used(server):
    source, _ = server.with_rules()
    url = f"/api/instances/{source}/uploads"
    assert server.client.get(url).json()["rules_changed"] is False

    rules = yaml.safe_load(RULES)
    rules["id_pattern"] = "NOTHING-(\\d+)"
    (server.configs / "rules.yml").write_text(yaml.safe_dump(rules), encoding="utf-8")

    assert server.client.get(url).json()["rules_changed"] is True


def test_a_slow_upload_does_not_hold_up_the_rest_for_ever(tmp_path):
    server = Server(tmp_path, timing=Timing(quiet=60.0, max_wait=0.2, idle=5.0, poll=0.01))
    with server.running():
        source, _ = server.with_rules()

        server.upload(source, "Second.docx", word_bytes(("BR-002", "Two.")))
        jobs = server.settle(source, timeout=5)

        assert outcomes(jobs[0])["Second.docx"] == "updated"


def test_a_failed_run_is_not_started_again_until_something_changes(server):
    source, _ = server.with_rules()
    (server.data / "uploads" / source / "First.docx").unlink()

    server.upload(source, "Second.docx", word_bytes(("BR-002", "Two.")))
    server.settle(source)
    time.sleep(0.3)

    assert [j["status"] for j in server.jobs(source)] == ["failed", "completed"]


def test_uploads_not_yet_read_are_read_after_a_restart(tmp_path):
    server = Server(tmp_path, timing=Timing(quiet=60.0, max_wait=60.0, poll=0.01))
    with server.running():
        source, _ = server.with_rules()
        server.upload(source, "Second.docx", word_bytes(("BR-002", "Two.")))
        assert len(server.jobs(source)) == 1

    server.timing = QUICK
    with server.running():
        jobs = server.settle(source)

        assert outcomes(jobs[0])["Second.docx"] == "updated"


# --- deleting a source, restarting, the log ------------------------------------


def test_deleting_a_source_keeps_its_files_for_thirty_days(server):
    source, _ = server.with_rules()
    server.sink.deletes.clear()

    assert server.client.delete(f"/api/instances/{source}", headers=HEADER).status_code == 204

    kept = server.data / "uploads-removed" / "sources" / source
    assert [p.name for p in kept.iterdir()] == ["First.docx"]
    assert not (server.data / "uploads" / source).exists()
    assert server.sink.deletes == []

    server.now += timedelta(days=31)
    with server.running():
        assert not kept.exists()


def test_the_log_says_what_happened_but_not_from_where(server):
    source, first = server.with_rules()
    server.remove(source, first)

    log = server.client.get(f"/api/instances/{source}/uploads").json()["log"]

    assert [(e["action"], e["name"]) for e in log] == [("removed", "First.docx"), ("uploaded", "First.docx")]
    assert set(log[0]) == {"time", "action", "name"}
    rows = connect(str(server.tmp / "db.sqlite3")).execute("SELECT address FROM upload_log").fetchall()
    assert rows and all(address for (address,) in rows)

    server.now += timedelta(days=91)
    with server.running():
        assert server.client.get(f"/api/instances/{source}/uploads").json()["log"] == []


def test_the_data_folder_can_move(server, tmp_path):
    source, _ = server.with_rules()

    server.data.rename(tmp_path / "moved")
    server.data = tmp_path / "moved"
    with server.running():
        job = server.run(source)

        assert outcomes(job) == {"First.docx": "skipped"}


# --- while a run is going -----------------------------------------------------


class Held:
    """The sink blocks the run on its next write until released."""

    def __init__(self, server: Server) -> None:
        self.started, self.release = threading.Event(), threading.Event()
        write = server.sink.write

        def blocking(doc_id: str, result: Any) -> Any:
            self.started.set()
            assert self.release.wait(timeout=5)
            return write(doc_id, result)

        server.sink.write = blocking  # type: ignore[method-assign]


def test_files_arriving_during_a_run_get_one_more_run(server):
    source, _ = server.with_rules()
    held = Held(server)
    server.upload(source, "Second.docx", word_bytes(("BR-002", "Two.")))
    assert held.started.wait(timeout=5)

    server.upload(source, "Third.docx", word_bytes(("BR-003", "Three.")))
    server.upload(source, "Fourth.docx", word_bytes(("BR-004", "Four.")))
    again = server.client.post("/api/jobs", json={"instance_id": source, "config_id": "rules"})
    deleted = server.client.delete(f"/api/instances/{source}", headers=HEADER)
    held.release.set()
    jobs = server.settle(source)

    assert (again.status_code, deleted.status_code) == (409, 409)
    assert len(jobs) == 3
    assert outcomes(jobs[0])["Third.docx"] == outcomes(jobs[0])["Fourth.docx"] == "updated"


def cancel_the_running_job(server: Server, source: str, held: Held) -> None:
    server.client.post(f"/api/jobs/{server.jobs(source)[0]['id']}/cancel")
    held.release.set()


def test_cancelling_a_run_starts_no_other(server):
    source, _ = server.with_rules()
    held = Held(server)
    server.upload(source, "Second.docx", word_bytes(("BR-002", "Two.")))
    assert held.started.wait(timeout=5)

    cancel_the_running_job(server, source, held)
    time.sleep(0.3)

    assert [j["status"] for j in server.jobs(source)] == ["cancelled", "completed"]


def test_files_that_arrived_during_a_cancelled_run_are_still_read(server):
    source, _ = server.with_rules()
    held = Held(server)
    server.upload(source, "Second.docx", word_bytes(("BR-002", "Two.")))
    assert held.started.wait(timeout=5)
    server.upload(source, "Third.docx", word_bytes(("BR-003", "Three.")))

    cancel_the_running_job(server, source, held)
    jobs = server.settle(source)

    assert [j["status"] for j in jobs] == ["completed", "cancelled", "completed"]
    assert server.documents(source)["Third.docx"] == "read"


# --- failures halfway -----------------------------------------------------------


def contents(server: Server, source: str) -> dict[str, bytes]:
    return {p.name: p.read_bytes() for p in (server.data / "uploads" / source).iterdir()}


def test_a_full_disk_leaves_the_old_file(server, monkeypatch):
    source, _ = server.with_rules()
    before = contents(server, source)

    def full(*args: Any) -> None:
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr("app.uploads.store._replace", full)
    resp = server.put(source, "First.docx", word_bytes(("BR-002", "Two.")), replace=True)

    assert resp.status_code == 507
    assert "First.docx wasn't saved" in resp.json()["detail"]
    assert contents(server, source) == before
    assert server.removed(source) == []
    assert leftovers(server) == []


@pytest.mark.parametrize("stops_at", ["_keep", "_replace", "_record"])
def test_a_change_a_stopped_server_left_half_done_is_finished(server, monkeypatch, stops_at):
    source, first = server.with_rules()
    new = word_bytes(("BR-002", "Two."))

    class Stopped(BaseException):
        pass

    def stop(*args: Any) -> None:
        raise Stopped

    target = "app.uploads.store.UploadStore._record" if stops_at == "_record" else f"app.uploads.store.{stops_at}"
    staged = server.data / "uploads-staging" / "half"
    staged.parent.mkdir(exist_ok=True)
    staged.write_bytes(new)
    store = UploadStore(connect(str(server.tmp / "db.sqlite3")), server.data)
    with monkeypatch.context() as patched:
        patched.setattr(target, stop)
        with pytest.raises(Stopped):
            store.add(source, staged, "First.docx", replace=True, address="x")

    with server.running():
        server.settle(source)

        assert contents(server, source) == {"First.docx": new}
        assert [f["why"] for f in server.removed(source)] == ["replaced"]
        assert leftovers(server) == []
        assert server.restore(source, first, replace=True).status_code == 204


# These need a client that sends the body as it is made: `TestClient` takes it
# all in first.


@asynccontextmanager
async def streaming(server: Server) -> AsyncIterator[tuple[httpx.AsyncClient, str]]:
    app = server.app()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test", headers=HEADER) as client:
        resp = await client.post(
            "/api/instances", json={"source_type": "docx", "sinks": ["dryrun"], "uploads": True}
        )
        yield client, f"/api/instances/{resp.json()['instance_id']}/files"


async def test_the_size_is_checked_while_the_body_arrives(tmp_path):
    server = Server(tmp_path, env={"KNOTLORE_UPLOAD_MAX_FILE_MB": "1"})
    sent: list[int] = []

    async def chunks() -> AsyncIterator[bytes]:
        for n in range(20):
            sent.append(n)
            yield b"x" * (512 * 1024)

    async with streaming(server) as (client, url):
        resp = await client.put(url, params={"name": "Spec.docx"}, content=chunks())

    assert resp.status_code == 413
    assert "KNOTLORE_UPLOAD_MAX_FILE_MB" in resp.json()["detail"]
    # Refused at the third chunk, not after the last.
    assert len(sent) == 3
    assert leftovers(server) == []


async def test_an_upload_that_stops_arriving_is_dropped(tmp_path):
    server = Server(tmp_path, timing=Timing(idle=0.2))

    async def stalls() -> AsyncIterator[bytes]:
        yield b"PK"
        await asyncio.sleep(2)
        yield b"more"

    async with streaming(server) as (client, url):
        resp = await client.put(url, params={"name": "Spec.docx"}, content=stalls())

    assert resp.status_code == 408
    assert leftovers(server) == []


async def test_only_so_many_uploads_are_taken_in_at_once(tmp_path):
    server = Server(tmp_path, env={"KNOTLORE_UPLOAD_MAX_IN_FLIGHT": "1"})
    statuses: list[int] = []

    async with streaming(server) as (client, url):

        async def while_arriving() -> AsyncIterator[bytes]:
            other = await client.put(url, params={"name": "Other.docx"}, content=word_bytes())
            statuses.append(other.status_code)
            yield word_bytes()

        resp = await client.put(url, params={"name": "Spec.docx"}, content=while_arriving())

    assert (resp.status_code, statuses) == (201, [503])


def test_renaming_a_file_s_case_by_hand_removes_nothing(server):
    source, _ = server.with_rules()
    folder = server.data / "uploads" / source
    (folder / "First.docx").rename(folder / "first.docx")
    server.sink.deletes.clear()

    job = server.run(source)

    assert (job["status"], job["error_code"]) == ("failed", "files_missing")
    assert server.sink.deletes == []


def test_a_document_that_failed_doesn_t_count_as_read_with_other_rules(server):
    source, _ = server.with_rules()
    hashes = HashStore(connect(str(server.tmp / "db.sqlite3")))
    [document] = hashes.documents(source)
    (server.configs / "rules.yml").write_text(RULES.replace("id_format:", "id_format: x #"), encoding="utf-8")
    assert server.client.get(f"/api/instances/{source}/uploads").json()["rules_changed"] is True

    hashes.record_failure(source, document.doc_id, document.label, "damaged")

    assert server.client.get(f"/api/instances/{source}/uploads").json()["rules_changed"] is False


async def test_an_upload_that_trickles_in_for_too_long_is_dropped(tmp_path):
    server = Server(tmp_path, timing=Timing(idle=1.0, longest=0.3))

    async def trickles() -> AsyncIterator[bytes]:
        for _ in range(20):
            yield b"P"
            await asyncio.sleep(0.1)

    async with streaming(server) as (client, url):
        resp = await client.put(url, params={"name": "Spec.docx"}, content=trickles())

    assert resp.status_code == 408
    assert leftovers(server) == []


def test_restoring_over_the_same_name_in_another_case_keeps_the_restored_file(server):
    """On Windows and macOS the two spellings are one file; elsewhere the other
    one has to go."""
    source, _ = server.with_rules()
    first = server.client.get(f"/api/instances/{source}/documents").json()["documents"][0]["file_id"]
    original = contents(server, source)["First.docx"]
    server.remove(source, first)
    server.settle(source)
    (server.data / "uploads" / source / "first.docx").write_bytes(word_bytes(("BR-002", "By hand.")))
    assert server.run(source)["status"] == "completed"

    assert server.restore(source, first, replace=True).status_code == 204

    assert contents(server, source) == {"First.docx": original}
    server.settle(source)
    assert server.documents(source) == {"First.docx": "read"}
    assert [(f["name"], f["why"]) for f in server.removed(source)] == [("first.docx", "replaced")]


def test_a_failure_after_the_new_file_is_in_place_is_finished_not_undone(server, monkeypatch):
    source, _ = server.with_rules()
    new = word_bytes(("BR-002", "Two."))
    original = store_module._sync_folder

    def failing(folder: Path) -> None:
        if folder.name == source and contents(server, source).get("First.docx") == new:
            raise OSError(errno.EIO, "Input/output error")
        original(folder)

    with monkeypatch.context() as patched:
        patched.setattr(store_module, "_sync_folder", failing)
        resp = server.put(source, "First.docx", new, replace=True)

    assert resp.status_code == 500
    assert "will be finished" in resp.json()["detail"]
    with server.running():
        server.settle(source)
        assert contents(server, source) == {"First.docx": new}
        assert [f["why"] for f in server.removed(source)] == ["replaced"]


@pytest.mark.parametrize("after_the_move", [False, True])
def test_a_disk_sqlite_finds_full_is_said_to_be_full(server, monkeypatch, after_the_move):
    source, _ = server.with_rules()

    def full(*args: Any, **kwargs: Any) -> None:
        raise sqlite3.OperationalError("database or disk is full")

    monkeypatch.setattr(UploadStore, "_record" if after_the_move else "_begin", full)
    resp = server.put(source, "Second.docx")

    assert resp.status_code == 507
    assert "disk is full" in resp.json()["detail"]
    assert ("will be finished" in resp.json()["detail"]) == after_the_move


def test_a_change_that_never_happened_is_dropped_not_recorded(server):
    """As after a rollback that couldn't delete its record."""
    source, _ = server.with_rules()
    before = contents(server, source)
    conn = connect(str(server.tmp / "db.sqlite3"))
    store = UploadStore(conn, server.data)
    [live] = store.live(source)
    store._begin(
        {
            "instance_id": source, "out": live.id, "out_name": live.name,
            "incoming": str(server.data / "uploads-staging" / "gone"), "name": live.name,
            "row": ["new", 1, "not-its-md5", live.uploaded_at], "action": "replaced", "address": "x",
        }
    )

    with server.running():
        assert [f.id for f in store.live(source)] == [live.id]
        assert contents(server, source) == before
        assert server.removed(source) == []


def test_folders_are_flushed_before_a_change_is_recorded(server, monkeypatch):
    source, _ = server.with_rules()
    events: list[str] = []
    record = UploadStore._record

    def recording(self: UploadStore, *args: Any) -> None:
        events.append("recorded")
        record(self, *args)

    monkeypatch.setattr(store_module, "_sync_folder", lambda folder: events.append(folder.name))
    monkeypatch.setattr(UploadStore, "_record", recording)

    server.upload(source, "First.docx", word_bytes(("BR-002", "Two.")), replace=True)

    assert events.index("uploads-removed") < events.index(source) < events.index("recorded")
    assert "uploads-staging" in events[: events.index("recorded")]


def test_a_missing_file_can_simply_be_uploaded_again(server):
    source, _ = server.with_rules()
    (server.data / "uploads" / source / "First.docx").unlink()
    assert server.run(source)["status"] == "failed"

    assert server.client.get(f"/api/instances/{source}/uploads").json()["names"] == []
    before = len(server.jobs(source))
    server.upload(source, "first.docx")
    deadline = time.monotonic() + 10
    while len(server.jobs(source)) == before and time.monotonic() < deadline:
        time.sleep(0.02)
    jobs = server.settle(source)

    assert jobs[0]["status"] == "completed"
    assert server.documents(source) == {"First.docx": "read"}
    assert server.removed(source) == []


def test_a_removed_file_goes_back_over_a_missing_one_without_asking(server):
    source, first = server.with_rules()
    server.upload(source, "First.docx", word_bytes(("BR-002", "Two.")), replace=True)
    (server.data / "uploads" / source / "First.docx").unlink()

    [removed] = server.removed(source)
    assert removed["name_in_use"] is False
    assert server.restore(source, first).status_code == 204


def test_no_answer_about_uploaded_files_says_where_they_are(server, monkeypatch):
    source, _ = server.with_rules()
    folder = server.data / "uploads" / source
    read_bytes = Path.read_bytes

    def refused(path: Path) -> bytes:
        if path.parent.name == source:
            raise PermissionError(errno.EACCES, "Permission denied", str(path))
        return read_bytes(path)

    monkeypatch.setattr(Path, "read_bytes", refused)
    job = server.run(source)

    assert job["status"] == "failed"
    assert source not in job["error"] and "First.docx" in job["error"], job["error"]


def test_an_empty_upload_source_is_named_not_located(server):
    source = server.create()
    folder = str(server.data / "uploads" / source)

    for resp in (
        server.client.post("/api/configs/suggest", json={"source_type": "docx", "source_path": folder}),
        server.client.post("/api/configs/rules/preview", data={"source_path": folder}),
    ):
        assert resp.status_code == 422
        assert "this source's uploaded files" in resp.json()["detail"]["message"]
        assert source not in resp.text


def test_the_page_is_not_told_a_run_will_start_after_one_failed(server):
    source, _ = server.with_rules()
    (server.data / "uploads" / source / "First.docx").unlink()
    server.upload(source, "Second.docx", word_bytes(("BR-002", "Two.")))
    server.settle(source)
    time.sleep(0.2)

    assert server.client.get(f"/api/instances/{source}/uploads").json()["unread"] is False


def test_preview_errors_name_no_server_path_nor_advise_about_mounts(tmp_path):
    server = Server(
        tmp_path, env={"KNOTLORE_IN_CONTAINER": "1", "KNOTLORE_SOURCES_DIR": "/sources", "KNOTLORE_SOURCES_HOST": "/h/o"}
    )
    with server.running():
        source = server.create()
        folder = str(server.data / "uploads" / source)
        empty = [
            server.client.post("/api/configs/suggest", json={"source_type": "docx", "source_path": folder}),
            server.client.post("/api/configs/rules/preview", data={"source_path": folder}),
        ]
        server.upload(source, "First.docx")
        gone = server.client.post("/api/configs/rules/preview", data={"source_path": folder, "document": "No.docx"})

        for resp in empty:
            assert "/h/o" not in resp.text and "Docker" not in resp.text, resp.text
        assert gone.status_code == 404
        assert source not in gone.text, gone.text


def test_a_replaced_file_shows_its_new_text_in_the_next_preview(server):
    """A preview keeps what it read (#222), by what the file holds."""
    source = server.create()
    folder = str(server.data / "uploads" / source)
    server.upload(source, "First.docx", word_bytes(("BR001", "Old text.")))

    def texts() -> list[str]:
        resp = server.client.post("/api/configs/rules/preview", data={"source_path": folder})
        assert resp.status_code == 200, resp.text
        return [entity["properties"]["body"] for entity in resp.json()["entities"]]

    assert texts() == ["Old text."]
    server.upload(source, "First.docx", word_bytes(("BR001", "New text.")), replace=True)
    assert texts() == ["New text."]
