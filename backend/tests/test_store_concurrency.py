"""One SQLite connection is shared by every store and used from several
threads (#108). Threads running the same statement on it share the prepared
statement, so an unlocked read can raise or return another call's row."""

from __future__ import annotations

import sys
import threading
from collections.abc import Callable, Iterator
from typing import Any

import pytest

from app.jobs.store import CorrectionStore, HashStore, InstanceStore, JobStore, connect
from app.plugins.store import PluginStore, Registration

_READERS = 4
_READS = 400


class _Stores:
    def __init__(self) -> None:
        conn = connect(":memory:")
        self.hashes = HashStore(conn)
        self.corrections = CorrectionStore(conn)
        self.instances = InstanceStore(conn)
        self.jobs = JobStore(conn)
        self.plugins = PluginStore(conn)

        self.instances.create_instance("i", "A", "docx", "/a", ["neo4j"], "t0")
        self.jobs.create_job("j", "i", "docx", "/a", ["neo4j"], "cfg", "t0")
        self.hashes.set_hash("i", "d", "h", "t0", prompt_version="1", model="m", label="d.md", config_fingerprint="f")
        self.hashes.set_hash("i", "w", "h", "t0", awaiting_links=True)
        self.corrections.log("delete", "TRACES_TO", "a", "b", None, "t0")
        self.plugins.register(Registration("p", "P", "http://p.test"))
        self.plugins.set_enabled("p", True)


_READ_CALLS: dict[str, Callable[[_Stores], Any]] = {
    "get_hash": lambda s: s.hashes.get_hash("i", "d"),
    "get_label": lambda s: s.hashes.get_label("i", "d"),
    "get_extraction_version": lambda s: s.hashes.get_extraction_version("i", "d"),
    "get_config_fingerprint": lambda s: s.hashes.get_config_fingerprint("i", "d"),
    "doc_ids_for_instance": lambda s: s.hashes.doc_ids_for_instance("i"),
    "labels": lambda s: s.hashes.labels(["d"]),
    "doc_ids_awaiting_links": lambda s: s.hashes.doc_ids_awaiting_links("i"),
    "tombstoned_edges": lambda s: s.corrections.tombstoned_edges(),
    "get_instance": lambda s: s.instances.get_instance("i"),
    "list_instances": lambda s: s.instances.list_instances(),
    "get_job": lambda s: s.jobs.get_job("j"),
    "list_jobs": lambda s: s.jobs.list_jobs(),
    "registrations": lambda s: s.plugins.registrations(),
    "enabled": lambda s: s.plugins.enabled("p"),
}


@pytest.fixture(autouse=True)
def _switch_threads_often() -> Iterator[None]:
    """Makes a clash all but certain within a few hundred reads."""
    interval = sys.getswitchinterval()
    sys.setswitchinterval(1e-6)
    yield
    sys.setswitchinterval(interval)


@pytest.mark.parametrize("name", _READ_CALLS)
def test_reads_stay_correct_while_other_threads_read_and_write(name: str) -> None:
    stores = _Stores()
    read = _READ_CALLS[name]
    expected = read(stores)
    wrong: list[str] = []
    done = threading.Event()

    def reader() -> None:
        for _ in range(_READS):
            try:
                got = read(stores)
                if got != expected:
                    wrong.append(f"returned {got!r}")
            except Exception as exc:
                wrong.append(f"raised {exc!r}")

    def writer() -> None:
        # Rows that no read above returns.
        n = 0
        while not done.is_set():
            stores.hashes.set_hash("other", f"d{n}", "h", "t")
            n += 1

    writing = threading.Thread(target=writer)
    readers = [threading.Thread(target=reader) for _ in range(_READERS)]
    writing.start()
    for thread in readers:
        thread.start()
    for thread in readers:
        thread.join()
    done.set()
    writing.join()

    assert not wrong, f"{len(wrong)} of {_READERS * _READS} reads went wrong, first: {wrong[0]}"
