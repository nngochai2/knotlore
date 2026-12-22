"""Plugin state in the operational SQLite store (ADR-0039): registered
external plugins, and each local plugin's `enabled` flag."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from app.jobs.store import CONNECTION_LOCK, now_iso

_SCHEMA = """
CREATE TABLE IF NOT EXISTS registered_plugins (
    id TEXT PRIMARY KEY,
    label TEXT NOT NULL,
    url TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    health_url TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS plugin_state (
    id TEXT PRIMARY KEY,
    enabled INTEGER NOT NULL,
    updated_at TEXT NOT NULL
);
"""


@dataclass(frozen=True)
class Registration:
    id: str
    label: str
    url: str
    description: str = ""
    health_url: str | None = None


class DuplicateRegistrationError(Exception):
    pass


class PluginStore:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn
        # The connection is shared with the jobs store, so every use of it
        # takes the same lock (app/jobs/store.py).
        self._lock = CONNECTION_LOCK
        with self._lock:
            conn.executescript(_SCHEMA)

    def registrations(self) -> list[Registration]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, label, url, description, health_url FROM registered_plugins ORDER BY id"
            ).fetchall()
        return [Registration(*row) for row in rows]

    def register(self, reg: Registration) -> None:
        with self._lock:
            try:
                self._conn.execute(
                    "INSERT INTO registered_plugins (id, label, url, description, health_url, created_at)"
                    " VALUES (?, ?, ?, ?, ?, ?)",
                    (reg.id, reg.label, reg.url, reg.description, reg.health_url, now_iso()),
                )
            except sqlite3.IntegrityError:
                raise DuplicateRegistrationError(reg.id) from None
            self._conn.commit()

    def unregister(self, plugin_id: str) -> bool:
        with self._lock:
            cur = self._conn.execute("DELETE FROM registered_plugins WHERE id = ?", (plugin_id,))
            self._conn.commit()
            return cur.rowcount > 0

    def enabled(self, plugin_id: str) -> bool | None:
        """The stored flag, or None if Start/Stop was never used on it."""
        with self._lock:
            row = self._conn.execute(
                "SELECT enabled FROM plugin_state WHERE id = ?", (plugin_id,)
            ).fetchone()
        return None if row is None else bool(row[0])

    def set_enabled(self, plugin_id: str, enabled: bool) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO plugin_state (id, enabled, updated_at) VALUES (?, ?, ?)"
                " ON CONFLICT(id) DO UPDATE SET enabled = excluded.enabled, updated_at = excluded.updated_at",
                (plugin_id, int(enabled), now_iso()),
            )
            self._conn.commit()
