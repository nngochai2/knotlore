"""`GET /api/instances/{id}/documents` (#211): a source's documents, searched,
filtered and paged on the server."""

from __future__ import annotations

import unicodedata
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.jobs.store import HashStore, InstanceStore, SourceKeyStore, SplitPlan, connect
from app.main import create_app


@pytest.fixture
def db(tmp_path: Path) -> str:
    path = str(tmp_path / "db.sqlite3")
    conn = connect(path)
    InstanceStore(conn).create_instance("one", "One", "docx", str(tmp_path), ["neo4j"], "2026-01-01")
    conn.close()
    return path


@pytest.fixture
def hashes(db: str) -> HashStore:
    return HashStore(connect(db))


@pytest.fixture
def client(tmp_path: Path, db: str) -> Iterator[TestClient]:
    with TestClient(create_app(db_path=db, configs_dir=str(tmp_path / "configs"))) as client:
        yield client


def read(hashes: HashStore, doc_id: str, label: str, warning: str | None = None) -> None:
    hashes.set_hash("one", doc_id, "v1", "2026-01-01T10:00:00+00:00", label=label, warning=warning)


def listed(client: TestClient, **params: object) -> dict:
    resp = client.get("/api/instances/one/documents", params=params)
    assert resp.status_code == 200, resp.text
    return resp.json()


def names(body: dict) -> list[str | None]:
    return [d["label"] for d in body["documents"]]


def test_documents_are_listed_by_name_with_their_state(client, hashes):
    read(hashes, "1", "billing/Invoices.docx", warning="No text for REQ-2.")
    read(hashes, "2", "Accounts.docx")
    hashes.record_failure("one", "3", "claims.docx", "damaged")

    body = listed(client)

    assert names(body) == ["Accounts.docx", "billing/Invoices.docx", "claims.docx"]
    assert body["documents"][1] == {
        "doc_id": "1",
        "label": "billing/Invoices.docx",
        "state": "warning",
        "warning": "No text for REQ-2.",
        "error": None,
        "last_read_at": "2026-01-01T10:00:00+00:00",
        "file_id": None,
        "unread": None,
    }
    assert body["total"] == 3
    assert body["counts"] == {"all": 3, "warning": 1, "failed": 1, "unread": 0}


def test_problems_are_the_warned_and_the_failed(client, hashes):
    read(hashes, "1", "a.docx", warning="No text.")
    read(hashes, "2", "b.docx")
    hashes.record_failure("one", "3", "c.docx", "damaged")

    assert names(listed(client, state="problems")) == ["a.docx", "c.docx"]


@pytest.mark.parametrize("typed", ["ĐẶC TẢ", "đặc tả", unicodedata.normalize("NFD", "đặc tả")])
def test_search_ignores_case_and_how_accents_are_stored(client, hashes, typed):
    read(hashes, "1", "Đặc tả thanh toán.docx")
    read(hashes, "2", "Accounts.docx")

    body = listed(client, q=typed)

    assert names(body) == ["Đặc tả thanh toán.docx"]
    assert body["total"] == 1
    # The counts are the whole source's.
    assert body["counts"]["all"] == 2


def test_a_page_is_a_slice_of_the_matches(client, hashes):
    for n in range(5):
        read(hashes, str(n), f"{n}.docx")

    body = listed(client, limit=2, offset=2)

    assert names(body) == ["2.docx", "3.docx"]
    assert body["total"] == 5


def test_search_covers_the_whole_source_not_the_page(client, hashes):
    for n in range(120):
        read(hashes, str(n), f"{n:03}.docx")

    body = listed(client, q="119")

    assert names(body) == ["119.docx"]
    assert len(listed(client)["documents"]) == 50


def test_an_unknown_source_is_not_found(client):
    assert client.get("/api/instances/nope/documents").status_code == 404


def test_a_split_renames_the_states_with_the_hash_rows(db, hashes):
    read(hashes, "old", "a.docx", warning="No text.")
    plan = SplitPlan(["one"], [], "docx", "specs", "key", {"old": "new"}, {}, {}, {}, [])

    SourceKeyStore(connect(db)).finish_split(plan)

    assert [(d.doc_id, d.state) for d in hashes.documents("one")] == [("new", "warning")]
