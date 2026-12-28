"""A write that fails must not leave a transaction open on the shared
connection (#114): it would keep the database file locked against other
connections, such as `cli.py ingest --db`, and the next commit would take
whatever half of the write had gone through."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from app.jobs.store import CorrectionStore, HashStore, InstanceStore, JobStore, connect
from app.pipeline.types import JobResult
from app.plugins.store import DuplicateRegistrationError, PluginStore, Registration


class _Stores:
    def __init__(self, path: str) -> None:
        self.conn = connect(path)
        self.hashes = HashStore(self.conn)
        self.corrections = CorrectionStore(self.conn)
        self.instances = InstanceStore(self.conn)
        self.jobs = JobStore(self.conn)
        self.plugins = PluginStore(self.conn)

        self.instances.create_instance("i", "A", "docx", "/a", ["neo4j"], "t0")
        self.jobs.create_job("j", "i", "docx", "/a", ["neo4j"], "cfg", "t0")
        self.hashes.set_hash("i", "d", "h", "t0", config_fingerprint="f")
        self.hashes.set_hash("i", "w", "h", "t0", awaiting_links=True)
        self.plugins.register(Registration("p", "P", "http://p.test"))


@pytest.fixture
def db_path(tmp_path: Path) -> str:
    return str(tmp_path / "knotlore.sqlite3")


@pytest.fixture
def stores(db_path: str) -> Iterator[_Stores]:
    stores = _Stores(db_path)
    yield stores
    stores.conn.close()


def _assert_another_connection_can_write(db_path: str) -> None:
    other = sqlite3.connect(db_path, timeout=0)
    try:
        other.execute(
            "INSERT INTO corrections (timestamp, action, rel_type, from_node_id, to_node_id) "
            "VALUES ('t', 'create', 'R', 'a', 'b')"
        )
        other.commit()
    finally:
        other.close()


def test_a_rejected_duplicate_registration_leaves_the_database_writable(
    stores: _Stores, db_path: str
) -> None:
    with pytest.raises(DuplicateRegistrationError):
        stores.plugins.register(Registration("p", "Other", "http://other.test"))

    _assert_another_connection_can_write(db_path)
    assert stores.plugins.registrations() == [Registration("p", "P", "http://p.test")]


# Each of these changes a row, so its commit needs the database to itself.
_WRITES: dict[str, Callable[[_Stores], Any]] = {
    "set_hash": lambda s: s.hashes.set_hash("i", "d", "h2", "t1"),
    "forget_config_fingerprint": lambda s: s.hashes.forget_config_fingerprint("i", "d"),
    "delete_hash": lambda s: s.hashes.delete_hash("i", "d"),
    "mark_linked": lambda s: s.hashes.mark_linked("i", ["w"]),
    "log": lambda s: s.corrections.log("delete", "R", "a", "b", None, "t1"),
    "create_instance": lambda s: s.instances.create_instance("i2", "B", "docx", "/b", ["neo4j"], "t1"),
    "update_instance": lambda s: s.instances.update_instance("i", "t1", name="B", source_path="/b"),
    "delete_instance": lambda s: s.instances.delete_instance("i"),
    "create_job": lambda s: s.jobs.create_job("j2", "i", "docx", "/a", ["neo4j"], "cfg", "t1"),
    "mark_running": lambda s: s.jobs.mark_running("j", "t1"),
    "record_progress": lambda s: s.jobs.record_progress("j", 0.5, "t1"),
    "complete_job": lambda s: s.jobs.complete_job("j", "completed", JobResult(), "t1"),
    "fail_job": lambda s: s.jobs.fail_job("j", "boom", "t1"),
    "fail_unfinished_jobs": lambda s: s.jobs.fail_unfinished_jobs("boom", "t1"),
    "register": lambda s: s.plugins.register(Registration("q", "Q", "http://q.test")),
    "unregister": lambda s: s.plugins.unregister("p"),
    "set_enabled": lambda s: s.plugins.set_enabled("p", False),
}


@pytest.mark.parametrize("name", _WRITES)
def test_a_write_whose_commit_fails_is_rolled_back(name: str, stores: _Stores, db_path: str) -> None:
    stores.conn.execute("PRAGMA busy_timeout = 0")
    reader = sqlite3.connect(db_path)
    try:
        # An open read transaction: the write can start, but not commit.
        reader.execute("BEGIN")
        reader.execute("SELECT * FROM instances").fetchall()

        with pytest.raises(sqlite3.OperationalError, match="locked"):
            _WRITES[name](stores)

        assert not stores.conn.in_transaction
    finally:
        reader.close()


# Statements the database itself can reject.
_REJECTED: dict[str, Callable[[_Stores], Any]] = {
    # The Instance was deleted after the caller looked it up.
    "create_job": lambda s: s.jobs.create_job("j2", "gone", "docx", "/a", ["neo4j"], "cfg", "t1"),
    "log": lambda s: s.corrections.log("merge", "R", "a", "b", None, "t1"),
    "complete_job": lambda s: s.jobs.complete_job("j", "done", JobResult(), "t1"),  # type: ignore[arg-type]
}


@pytest.mark.parametrize("name", _REJECTED)
def test_a_rejected_statement_leaves_the_database_writable(
    name: str, stores: _Stores, db_path: str
) -> None:
    with pytest.raises(sqlite3.IntegrityError):
        _REJECTED[name](stores)

    _assert_another_connection_can_write(db_path)
