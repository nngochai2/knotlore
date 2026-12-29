"""The server's background graph upgrade (ADR-0050)."""

from __future__ import annotations

import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import main


def test_shutdown_waits_for_the_startup_upgrade(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Or the driver could be closed while the upgrade is still using it."""
    started, finished = threading.Event(), threading.Event()

    def slow_upgrade() -> None:
        started.set()
        time.sleep(0.2)
        finished.set()

    monkeypatch.setattr(main, "upgrade_at_startup", slow_upgrade)

    with TestClient(main.create_app(db_path=str(tmp_path / "k.sqlite3"))):
        assert started.wait(timeout=5)

    assert finished.is_set()
