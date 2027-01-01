"""Upload sources that Add source made and nobody ran (#213): removed, with
their files set aside, once nothing has happened to them for 30 days. Anything
else is left alone."""

from __future__ import annotations

import argparse
import sys
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
import yaml
from fakes_jobs import RecordingSink
from test_api_uploads import HEADER, RULES, Server

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import cli  # noqa: E402

DAY = timedelta(days=1)


@pytest.fixture
def server(tmp_path: Path) -> Server:
    return Server(tmp_path)


def wizard_source(server: Server, name: str = "Specs") -> str:
    resp = server.client.post(
        "/api/instances",
        json={
            "source_type": "docx",
            "sinks": ["dryrun"],
            "uploads": True,
            "name": name,
            "remove_if_unrun": True,
        },
        headers=HEADER,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["instance_id"]


def exists(server: Server, source: str) -> bool:
    return server.client.get(f"/api/instances/{source}").status_code == 200


def after(server: Server, time: timedelta) -> None:
    """Restarts the server that long from now: it looks for what to remove."""
    server.now += time


def state(server: Server, source: str) -> dict[str, Any]:
    return server.client.get(f"/api/instances/{source}/uploads").json()


def test_one_left_for_30_days_is_removed_and_its_files_kept(server):
    with server.running():
        source = wizard_source(server)
        server.upload(source, "a.docx")
    after(server, 30 * DAY)

    with server.running():
        assert not exists(server, source)
        assert (server.data / "uploads-removed" / "sources" / source / "a.docx").is_file()
        assert server.jobs(source) == []


def test_just_inside_the_limit_it_stays(server):
    with server.running():
        source = wizard_source(server)
        server.upload(source, "a.docx")
    after(server, 30 * DAY - timedelta(minutes=1))

    with server.running():
        assert exists(server, source)


def test_the_page_is_told_the_date_beforehand(server):
    with server.running():
        source = wizard_source(server)

        assert state(server, source)["removes_at"] == (server.now + 30 * DAY).isoformat()


def test_one_made_through_the_api_is_never_removed(server):
    with server.running():
        source = server.create()
        server.upload(source, "a.docx")
        assert state(server, source)["removes_at"] is None
    after(server, 400 * DAY)

    with server.running():
        assert exists(server, source)


def test_one_that_ran_once_and_failed_is_never_removed(server):
    with server.running():
        source = wizard_source(server)
        server.upload(source, "a.docx")
        (server.configs / "broken.yml").write_text("layouts: 3\n", encoding="utf-8")
        resp = server.client.post("/api/jobs", json={"instance_id": source, "config_id": "broken"})
        assert resp.status_code == 201
        assert server.settle(source)[0]["status"] == "failed"
        assert state(server, source)["removes_at"] is None
    after(server, 400 * DAY)

    with server.running():
        assert exists(server, source)


def test_one_run_with_cli_is_never_removed(server, monkeypatch):
    with server.running():
        source = wizard_source(server)
        server.upload(source, "a.docx")
    monkeypatch.setenv("KNOTLORE_DATA_DIR", str(server.data))
    args = argparse.Namespace(
        source="docx",
        path=str(server.data / "uploads" / source),
        sink=["dryrun"],
        config=str(server.configs / "rules.yml"),
        db=str(server.tmp / "db.sqlite3"),
        allow_empty_source=False,
    )
    assert cli.run_ingest(args, sinks={"dryrun": RecordingSink}) == 0
    after(server, 400 * DAY)

    with server.running():
        assert server.jobs(source) == []
        assert exists(server, source)


@pytest.mark.parametrize("activity", ["upload", "remove", "suggest", "preview", "correct"])
def test_anything_done_with_it_starts_the_30_days_again(server, activity):
    with server.running():
        source = wizard_source(server)
        file = server.upload(source, "a.docx")
        folder = str(server.data / "uploads" / source)
        server.now += 29 * DAY
        if activity == "upload":
            server.upload(source, "b.docx")
        elif activity == "remove":
            assert server.remove(source, file).status_code == 204
        elif activity == "suggest":
            resp = server.client.post("/api/configs/suggest", json={"source_type": "docx", "source_path": folder})
            assert resp.status_code == 200, resp.text
        elif activity == "correct":
            resp = server.client.post(
                "/api/configs/correct/table",
                json={
                    "source_path": folder,
                    "data": yaml.safe_load(RULES),
                    "document": "a.docx",
                    "table": 1,
                },
            )
            assert resp.status_code == 200, resp.text
        else:
            resp = server.client.post("/api/configs/rules/preview", data={"source_path": folder})
            assert resp.status_code == 200, resp.text
    after(server, 29 * DAY)

    with server.running():
        assert exists(server, source)


def test_one_with_something_arriving_is_left(server):
    with server.running():
        source = wizard_source(server)
        uploads = server.client.app.state.uploads
        server.now += 31 * DAY
        uploads.arriving[source] = 1

        server.client.portal.call(uploads.remove_unrun)
        assert exists(server, source)

        uploads.arriving[source] = 0
        server.client.portal.call(uploads.remove_unrun)
        assert not exists(server, source)


def test_whoever_still_has_it_open_is_told_what_happened(server):
    with server.running():
        source = wizard_source(server)
        server.upload(source, "a.docx")
        server.now += 31 * DAY
        server.client.portal.call(server.client.app.state.uploads.remove_unrun)

        answers = [
            server.client.get(f"/api/instances/{source}"),
            server.client.get(f"/api/instances/{source}/uploads"),
            server.client.get(f"/api/instances/{source}/documents"),
            server.put(source, "b.docx"),
            server.client.post("/api/jobs", json={"instance_id": source, "config_id": "rules"}),
        ]

    for answer in answers:
        assert answer.status_code == 404, answer.text
        detail = answer.json()["detail"]
        # The source's page gets it marked as what became of one.
        detail = detail["message"] if isinstance(detail, dict) else detail
        assert "wasn't run" in detail and "can recover its files until" in detail
        assert str(server.data) not in detail


def test_one_a_person_deleted_says_so_too(server):
    with server.running():
        source = server.create()
        assert server.client.delete(f"/api/instances/{source}", headers=HEADER).status_code == 204

        detail = server.client.get(f"/api/instances/{source}").json()["detail"]
        assert detail["gone"] is True
        detail = detail["message"]

    assert "was deleted" in detail and "can recover its files until" in detail


def test_no_answer_in_the_flow_says_where_the_data_folder_is(server):
    """Only the source's own path, which the panels preview with."""
    with server.running():
        source = wizard_source(server)
        server.upload(source, "a.docx")
        folder = str(server.data / "uploads" / source)
        answers = [
            server.put(source, "a.docx"),
            server.put(source, "bad.docx", b"not a zip"),
            server.client.get(f"/api/instances/{source}/uploads"),
            server.client.get(f"/api/instances/{source}/documents"),
            server.client.post("/api/configs/suggest", json={"source_type": "docx", "source_path": folder}),
            server.client.post("/api/configs/rules/preview", data={"source_path": folder}),
        ]
        server.run(source)
        server.settle(source)
        answers += [
            server.client.get("/api/jobs", params={"instance_id": source}),
            server.client.get(f"/api/instances/{source}/documents"),
        ]

    data = str(server.data)
    for answer in answers:
        text = answer.text.replace(f'"source_path":"{folder}"'.replace("\\", "\\\\"), "")
        assert data not in text and data.replace("\\", "\\\\") not in text, answer.url


def test_only_an_upload_source_can_be_marked(server):
    with server.running():
        resp = server.client.post(
            "/api/instances",
            json={"source_type": "docx", "sinks": ["dryrun"], "source_path": "x", "remove_if_unrun": True},
        )

    assert resp.status_code == 422


def test_the_limit_is_a_setting(tmp_path):
    server = Server(tmp_path, env={"KNOTLORE_UPLOAD_UNRUN_DAYS": "2"})
    with server.running():
        source = wizard_source(server)
    after(server, 2 * DAY)

    with server.running():
        assert not exists(server, source)




def test_sources_nobody_named_are_told_apart(server):
    with server.running():
        names = [
            server.client.get(f"/api/instances/{server.create(name='')}").json()["name"] for _ in range(3)
        ]

    assert names == ["Uploaded documents", "Uploaded documents (2)", "Uploaded documents (3)"]
