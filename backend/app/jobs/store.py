"""Loom's operational store (spec §3, §4.2): instances, jobs, per-doc content
hashes, and the correction log. Never Neo4j — see `db/neo4j_client.py` for
that door.

This module owns table creation for the pieces specified in spec §6.1, §6.4
(hash tracking, corrections), §6.6/ADR-0025 (instance catalog, behind
`InstanceStore`) and §8 (job history, behind `JobStore`).
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading
import uuid
from collections import Counter
from collections.abc import Collection
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from app.pipeline.sinks.base import GRAPH_SINKS
from app.pipeline.sources.ids import FOLDER_SOURCES, canonical_path
from app.pipeline.types import DocStatus, ExtractionVersion, JobResult, OrphanFlag


def now_iso() -> str:
    """The single `created_at`/`updated_at` timestamp format every writer in
    this module (and the API routers built on it) uses — shared so
    `JobRunner` and the Instances API don't each keep their own copy."""
    return datetime.now(UTC).isoformat()


_SCHEMA = """
CREATE TABLE IF NOT EXISTS doc_hashes (
    instance_id TEXT NOT NULL,
    doc_id TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    prompt_version TEXT,
    model TEXT,
    updated_at TEXT NOT NULL,
    label TEXT,
    config_fingerprint TEXT,
    PRIMARY KEY (instance_id, doc_id)
);

CREATE TABLE IF NOT EXISTS corrections (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,
    action TEXT NOT NULL CHECK (action IN ('create', 'retype', 'delete')),
    rel_type TEXT NOT NULL,
    from_node_id TEXT NOT NULL,
    to_node_id TEXT NOT NULL,
    originating_rule_id TEXT
);

CREATE TABLE IF NOT EXISTS instances (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    source_type TEXT NOT NULL,
    source_path TEXT NOT NULL,
    sinks TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    source_key TEXT,
    UNIQUE (source_type, source_path, sinks)
);

-- The Instances whose files are uploaded (#212, app/uploads/store.py), and how
-- far runs have read their changes.
CREATE TABLE IF NOT EXISTS upload_sources (
    instance_id TEXT PRIMARY KEY,
    changes INTEGER NOT NULL DEFAULT 0,
    changes_read INTEGER NOT NULL DEFAULT 0,
    -- Made by Add source and never run, so removed once left alone (#213).
    remove_if_unrun INTEGER NOT NULL DEFAULT 0,
    -- When something was last done with it.
    active_at TEXT
);

CREATE TABLE IF NOT EXISTS upload_files (
    id TEXT PRIMARY KEY,
    instance_id TEXT NOT NULL,
    name TEXT NOT NULL,
    name_key TEXT NOT NULL,
    size INTEGER NOT NULL,
    md5 TEXT NOT NULL,
    uploaded_at TEXT NOT NULL,
    -- Set while the file is kept to be restored.
    removed_at TEXT,
    removed_why TEXT
);

CREATE UNIQUE INDEX IF NOT EXISTS upload_files_in_use
    ON upload_files (instance_id, name_key) WHERE removed_at IS NULL;

-- Changes to uploaded files begun and not finished.
CREATE TABLE IF NOT EXISTS upload_ops (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    plan TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS upload_deleted (
    instance_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    size INTEGER NOT NULL,
    deleted_at TEXT NOT NULL,
    -- 'unrun' for one removed because it was never run.
    why TEXT
);

CREATE TABLE IF NOT EXISTS upload_log (
    time TEXT NOT NULL,
    action TEXT NOT NULL,
    instance_id TEXT NOT NULL,
    name TEXT NOT NULL,
    address TEXT NOT NULL
);

-- A `split-ids` that hasn't finished, so it can be repeated (ADR-0044).
CREATE TABLE IF NOT EXISTS id_splits (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    plan TEXT NOT NULL
);

-- The key last used for each source folder (ADR-0044), by canonical path.
-- Deleting an Instance leaves its row.
CREATE TABLE IF NOT EXISTS source_keys (
    source_type TEXT NOT NULL,
    source_path TEXT NOT NULL,
    source_key TEXT NOT NULL,
    PRIMARY KEY (source_type, source_path)
);

CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY,
    instance_id TEXT NOT NULL REFERENCES instances(id) ON DELETE CASCADE,
    source_type TEXT NOT NULL,
    source_path TEXT NOT NULL,
    sinks TEXT NOT NULL,
    config_id TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('pending', 'running', 'completed', 'failed', 'cancelled')),
    progress REAL NOT NULL DEFAULT 0.0,
    result TEXT,
    error TEXT,
    error_code TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""

# One connection serves every store and `JobRunner`'s worker threads, so every
# use of it holds this lock: reads until their rows are fetched, writes through
# the commit or rollback. Reads need it too (#108): threads running the same
# statement share the connection's cached prepared statement, and reset each
# other's rows. Writes run as `with _LOCK, conn:`, so a failed one can't leave
# its transaction open (#114). Not re-entrant.
_LOCK = threading.Lock()
# The plugin store (app/plugins/store.py) shares this connection, and so this lock.
CONNECTION_LOCK = _LOCK


# Whether the `instances` row aliased `i` writes to the graph, as SQL. The
# source key rules look only at such Instances (ADR-0044).
_WRITES_GRAPH = (
    "EXISTS (SELECT 1 FROM json_each(i.sinks) WHERE value IN "
    f"({', '.join(repr(str(sink)) for sink in sorted(GRAPH_SINKS))}))"
)


def connect(db_path: str) -> sqlite3.Connection:
    """Open (creating if needed) the operational store at `db_path`.

    `db_path` may be ":memory:" for tests. Safe to call repeatedly against
    the same file — table creation is idempotent. `check_same_thread=False`
    because `JobRunner` writes progress from the worker thread `Pipeline.run`
    executes in, not the event-loop thread that opened the connection;
    `_LOCK` is what keeps that safe rather than SQLite's own checks.
    """
    conn = sqlite3.connect(db_path, check_same_thread=False)
    conn.execute("PRAGMA foreign_keys = ON")
    _drop_hashes_without_instance(conn)
    conn.executescript(_SCHEMA)
    _add_source_keys(conn)
    _add_job_error_codes(conn)
    _add_config_fingerprints(conn)
    _add_document_states(conn)
    for table, column, declared in (
        ("doc_states", "unread", "INTEGER"),
        ("upload_sources", "remove_if_unrun", "INTEGER NOT NULL DEFAULT 0"),
        ("upload_sources", "active_at", "TEXT"),
        ("upload_deleted", "why", "TEXT"),
    ):
        _add_column(conn, table, column, declared)
    return conn


def _add_column(conn: sqlite3.Connection, table: str, column: str, declared: str) -> None:
    """Upgrades a database from before the column. Earlier rows have the
    default."""

    def has_column() -> bool:
        return any(row[1] == column for row in conn.execute(f"PRAGMA table_info({table})"))

    if has_column():
        return
    conn.execute("BEGIN IMMEDIATE")
    try:
        # `cli.py` may have upgraded it while this waited for the database.
        if not has_column():
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {declared}")
        conn.commit()
    except BaseException:
        conn.rollback()
        raise


# The latest state of each document an Instance has read or failed to read
# (#211). A document that never read has a row here and none in `doc_hashes`.
# Not in `_SCHEMA`: an upgrade creates and fills it together.
_DOC_STATES = """
CREATE TABLE doc_states (
    instance_id TEXT NOT NULL,
    doc_id TEXT NOT NULL,
    label TEXT,
    -- From the last reading; a run that skips the document keeps it.
    warning TEXT,
    -- Set while the latest attempt failed.
    error TEXT,
    -- About the latest run only: links into new documents not yet added (#109).
    link_warning TEXT,
    PRIMARY KEY (instance_id, doc_id)
)
"""


def _add_document_states(conn: sqlite3.Connection) -> None:
    """Upgrades a database from before `doc_states`, filling it from the job
    history. All or nothing, so it is never left half filled."""

    def has_table() -> bool:
        found = conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'doc_states'")
        return found.fetchone() is not None

    if has_table():
        return
    conn.execute("BEGIN IMMEDIATE")
    try:
        # `cli.py` may have upgraded it while this waited for the database.
        if not has_table():
            conn.execute(_DOC_STATES)
            _fill_document_states(conn)
        conn.commit()
    except BaseException:
        conn.rollback()
        raise


def _fill_document_states(conn: sqlite3.Connection) -> None:
    """Replays every job result, oldest first. One that can't be read is
    passed over: this runs when the server starts."""
    jobs = conn.execute(
        "SELECT instance_id, status, result FROM jobs WHERE result IS NOT NULL ORDER BY created_at, id"
    )
    for instance_id, status, raw in jobs.fetchall():
        try:
            statuses = _deserialize_result(raw).doc_statuses
        except (ValueError, TypeError, KeyError, AttributeError):
            continue
        for s in statuses:
            if s.outcome == "updated":
                _record_read(conn, instance_id, s.doc_id, s.label, s.warning)
            elif s.outcome == "failed":
                _record_failure(conn, instance_id, s.doc_id, s.label, s.error or "")
            elif s.outcome == "skipped":
                _record_unchanged(conn, instance_id, s.doc_id, s.label, s.warning)
            else:
                _forget_state(conn, instance_id, s.doc_id)
        # A completed run found every document there was.
        if status == "completed" and statuses:
            _keep_states(conn, instance_id, [s.doc_id for s in statuses])
    # A document read and no longer recorded isn't the Instance's any more.
    conn.execute(
        "DELETE FROM doc_states WHERE error IS NULL AND NOT EXISTS ("
        "SELECT 1 FROM doc_hashes h WHERE h.instance_id = doc_states.instance_id "
        "AND h.doc_id = doc_states.doc_id)"
    )


# The writes to `doc_states`, for a caller that holds the lock and the
# transaction.
def _record_read(
    conn: sqlite3.Connection, instance_id: str, doc_id: str, label: str | None, warning: str | None
) -> None:
    conn.execute(
        "INSERT INTO doc_states (instance_id, doc_id, label, warning) VALUES (?, ?, ?, ?) "
        "ON CONFLICT (instance_id, doc_id) DO UPDATE SET label = COALESCE(excluded.label, label), "
        "warning = excluded.warning, error = NULL, link_warning = NULL",
        (instance_id, doc_id, label, warning),
    )


def _record_unread(conn: sqlite3.Connection, instance_id: str, doc_id: str, unread: bool | None) -> None:
    """With `_record_read`, which also fills a table that has no such column yet."""
    conn.execute(
        "UPDATE doc_states SET unread = ? WHERE instance_id = ? AND doc_id = ?", (unread, instance_id, doc_id)
    )


def _record_failure(
    conn: sqlite3.Connection, instance_id: str, doc_id: str, label: str | None, error: str
) -> None:
    conn.execute(
        "INSERT INTO doc_states (instance_id, doc_id, label, error) VALUES (?, ?, ?, ?) "
        "ON CONFLICT (instance_id, doc_id) DO UPDATE SET label = COALESCE(excluded.label, label), "
        "error = excluded.error, link_warning = NULL",
        (instance_id, doc_id, label, error),
    )


def _record_unchanged(
    conn: sqlite3.Connection, instance_id: str, doc_id: str, label: str | None, link_warning: str | None
) -> None:
    conn.execute(
        "INSERT INTO doc_states (instance_id, doc_id, label, link_warning) VALUES (?, ?, ?, ?) "
        "ON CONFLICT (instance_id, doc_id) DO UPDATE SET label = COALESCE(excluded.label, label), "
        # Kept until the links are written, whatever a run gets to (#109).
        "error = NULL, link_warning = COALESCE(excluded.link_warning, link_warning)",
        (instance_id, doc_id, label, link_warning),
    )


def _forget_state(conn: sqlite3.Connection, instance_id: str, doc_id: str) -> None:
    conn.execute("DELETE FROM doc_states WHERE instance_id = ? AND doc_id = ?", (instance_id, doc_id))


def _keep_states(conn: sqlite3.Connection, instance_id: str, doc_ids: Collection[str]) -> None:
    conn.execute(
        "DELETE FROM doc_states WHERE instance_id = ? AND doc_id NOT IN (SELECT value FROM json_each(?))",
        (instance_id, json.dumps(list(doc_ids))),
    )


def _add_job_error_codes(conn: sqlite3.Connection) -> None:
    """Upgrades a database from before `jobs.error_code` (#139). Earlier
    failures have none."""

    def has_column() -> bool:
        return any(row[1] == "error_code" for row in conn.execute("PRAGMA table_info(jobs)"))

    if has_column():
        return
    conn.execute("BEGIN IMMEDIATE")
    try:
        # `cli.py` may have upgraded it while this waited for the database.
        if not has_column():
            conn.execute("ALTER TABLE jobs ADD COLUMN error_code TEXT")
        conn.commit()
    except BaseException:
        conn.rollback()
        raise


def _add_config_fingerprints(conn: sqlite3.Connection) -> None:
    """Upgrades a database from before `doc_hashes.config_fingerprint` (#172).
    Earlier rows have none, so each document is read again once."""

    def has_column() -> bool:
        return any(row[1] == "config_fingerprint" for row in conn.execute("PRAGMA table_info(doc_hashes)"))

    if has_column():
        return
    conn.execute("BEGIN IMMEDIATE")
    try:
        # `cli.py` may have upgraded it while this waited for the database.
        if not has_column():
            conn.execute("ALTER TABLE doc_hashes ADD COLUMN config_fingerprint TEXT")
        conn.commit()
    except BaseException:
        conn.rollback()
        raise


def _add_source_keys(conn: sqlite3.Connection) -> None:
    """Upgrades a database from before source keys (ADR-0044): an Instance
    that has run keeps the empty key, so none of its ids change. One that
    never ran stays undecided. All or nothing, or a half-done upgrade would
    leave those that ran to be given new ids."""

    def has_keys() -> bool:
        return any(row[1] == "source_key" for row in conn.execute("PRAGMA table_info(instances)"))

    if has_keys():
        return
    conn.execute("BEGIN IMMEDIATE")
    try:
        # `cli.py` may have upgraded it while this waited for the database.
        if not has_keys():
            conn.execute("ALTER TABLE instances ADD COLUMN source_key TEXT")
            ran = conn.execute(
                f"SELECT id, source_type, source_path, {_WRITES_GRAPH} FROM instances i "
                "WHERE EXISTS (SELECT 1 FROM jobs j WHERE j.instance_id = i.id) "
                "OR EXISTS (SELECT 1 FROM doc_hashes h WHERE h.instance_id = i.id)"
            ).fetchall()
            for instance_id, source_type, source_path, writes_graph in ran:
                conn.execute("UPDATE instances SET source_key = '' WHERE id = ?", (instance_id,))
                if writes_graph:
                    conn.execute(
                        "INSERT OR IGNORE INTO source_keys VALUES (?, ?, '')",
                        (source_type, canonical_path(source_path)),
                    )
        conn.commit()
    except BaseException:
        conn.rollback()
        raise


def _drop_hashes_without_instance(conn: sqlite3.Connection) -> None:
    """Up to v0.1.0 `doc_hashes` rows weren't recorded per Instance, so none
    can be attributed to one (#94). Drop them; `_SCHEMA` recreates the table,
    and each Instance's next run re-ingests everything once, cleaning each
    document up before writing it."""
    columns = {row[1] for row in conn.execute("PRAGMA table_info(doc_hashes)")}
    if columns and "instance_id" not in columns:
        conn.execute("DROP TABLE doc_hashes")
        conn.commit()


# Marks a `doc_hashes.content_hash` whose document other documents may not have
# linked to yet (#109). Only `HashStore` sees it. A version that doesn't know
# it reads a changed document and re-ingests it, which also adds the links.
_AWAITING_LINKS = "awaiting-links|"

# The `content_hash` of a document an Instance has taken over but not yet
# written (ADR-0044, rule 3). No file has it, so the document is still written.
_CLAIMED = "claimed"


DocumentState = Literal["read", "warning", "failed"]


@dataclass(frozen=True)
class DocumentRecord:
    """One document of an Instance, as its page lists it (#211)."""

    doc_id: str
    # None for a row from before labels were recorded.
    label: str | None
    # When its content was last extracted, not when a run last saw it.
    last_read_at: str | None
    warning: str | None
    error: str | None
    # Something in it that looks like it should have been read wasn't (#213).
    # None where that can't be told.
    unread: bool | None = None

    @property
    def state(self) -> DocumentState:
        if self.error is not None:
            return "failed"
        return "warning" if self.warning else "read"


class HashStore:
    """The `doc_hashes` table (spec §6.1), behind the narrow get/set/delete
    surface `Pipeline.run` needs for incremental re-ingestion, and `doc_states`,
    which is written with it and read by a source's page (#211).

    A real seam rather than a bare `sqlite3.Connection` passed around: it
    keeps the SQL for "has this doc changed" and "which docs did we
    previously see for this Instance" in one place, and gives `Pipeline.run`
    something Protocol-shaped it can be tested against instead of `Any`.

    Every row belongs to one Instance (ADR-0025), so one Instance's run never
    skips or removes another's documents.
    """

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def get_hash(self, instance_id: str, doc_id: str) -> str | None:
        with _LOCK:
            row = self._conn.execute(
                "SELECT content_hash FROM doc_hashes WHERE instance_id = ? AND doc_id = ?",
                (instance_id, doc_id),
            ).fetchone()
        return str(row[0]).removeprefix(_AWAITING_LINKS) if row is not None else None

    def set_hash(
        self,
        instance_id: str,
        doc_id: str,
        content_hash: str,
        updated_at: str,
        *,
        prompt_version: str | None = None,
        model: str | None = None,
        label: str | None = None,
        awaiting_links: bool = False,
        config_fingerprint: str | None = None,
        warning: str | None = None,
        unread: bool | None = None,
    ) -> None:
        """`prompt_version`/`model` are the LLM re-extraction trigger fields
        (ADR-0020) — optional and `None` for sources/docs with no prose-
        extraction concept (the vast majority of calls), so every existing
        caller is unaffected.

        `awaiting_links` records that links into this document are still to be
        added from unchanged ones, until `mark_linked`.

        `warning` is what this reading said about the document, and `unread`
        whether it left something unread."""
        if awaiting_links:
            content_hash = _AWAITING_LINKS + content_hash
        with _LOCK, self._conn:
            self._conn.execute(
                "INSERT INTO doc_hashes "
                "(instance_id, doc_id, content_hash, prompt_version, model, updated_at, label, "
                "config_fingerprint) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT (instance_id, doc_id) DO UPDATE SET "
                "content_hash = excluded.content_hash, "
                "prompt_version = excluded.prompt_version, "
                "model = excluded.model, "
                "updated_at = excluded.updated_at, "
                "label = excluded.label, "
                "config_fingerprint = excluded.config_fingerprint",
                (
                    instance_id,
                    doc_id,
                    content_hash,
                    prompt_version,
                    model,
                    updated_at,
                    label,
                    config_fingerprint,
                ),
            )
            _record_read(self._conn, instance_id, doc_id, label, warning)
            _record_unread(self._conn, instance_id, doc_id, unread)

    def record_failure(self, instance_id: str, doc_id: str, label: str | None, error: str) -> None:
        with _LOCK, self._conn:
            _record_failure(self._conn, instance_id, doc_id, label, error)

    def record_unchanged(
        self, instance_id: str, doc_id: str, label: str | None, link_warning: str | None = None
    ) -> None:
        """A run found the document as it was last read, so any later failure
        is over. `link_warning` is about this run's links into new documents."""
        with _LOCK, self._conn:
            _record_unchanged(self._conn, instance_id, doc_id, label, link_warning)

    def keep_states(self, instance_id: str, doc_ids: Collection[str]) -> None:
        """Drops the state of every document a run didn't find."""
        with _LOCK, self._conn:
            _keep_states(self._conn, instance_id, doc_ids)

    def documents(self, instance_id: str) -> list[DocumentRecord]:
        """What the Instance has read, and what it has failed to read."""
        with _LOCK:
            rows = self._conn.execute(
                "WITH ids AS ("
                "SELECT doc_id FROM doc_hashes WHERE instance_id = :i AND content_hash != :claimed "
                "UNION SELECT doc_id FROM doc_states WHERE instance_id = :i) "
                "SELECT ids.doc_id, COALESCE(s.label, h.label), "
                "CASE WHEN h.content_hash != :claimed THEN h.updated_at END, "
                "s.warning, s.link_warning, s.error, s.unread "
                "FROM ids "
                "LEFT JOIN doc_hashes h ON h.instance_id = :i AND h.doc_id = ids.doc_id "
                "LEFT JOIN doc_states s ON s.instance_id = :i AND s.doc_id = ids.doc_id",
                {"i": instance_id, "claimed": _CLAIMED},
            ).fetchall()
        return [
            DocumentRecord(
                doc_id=doc_id,
                label=label,
                last_read_at=last_read_at,
                warning=" ".join(filter(None, (warning, link_warning))) or None,
                error=error,
                unread=None if unread is None else bool(unread),
            )
            for doc_id, label, last_read_at, warning, link_warning, error, unread in rows
        ]

    def doc_ids_awaiting_links(self, instance_id: str) -> set[str]:
        with _LOCK:
            rows = self._conn.execute(
                "SELECT doc_id FROM doc_hashes WHERE instance_id = ? AND substr(content_hash, 1, ?) = ?",
                (instance_id, len(_AWAITING_LINKS), _AWAITING_LINKS),
            ).fetchall()
        return {row[0] for row in rows}

    def mark_linked(self, instance_id: str, doc_ids: Collection[str]) -> None:
        with _LOCK, self._conn:
            self._conn.executemany(
                "UPDATE doc_hashes SET content_hash = substr(content_hash, ?) "
                "WHERE instance_id = ? AND doc_id = ? AND substr(content_hash, 1, ?) = ?",
                [
                    (len(_AWAITING_LINKS) + 1, instance_id, doc_id, len(_AWAITING_LINKS), _AWAITING_LINKS)
                    for doc_id in doc_ids
                ],
            )

    def clear_link_warnings(self, instance_id: str) -> None:
        with _LOCK, self._conn:
            self._conn.execute("UPDATE doc_states SET link_warning = NULL WHERE instance_id = ?", (instance_id,))

    def get_label(self, instance_id: str, doc_id: str) -> str | None:
        with _LOCK:
            row = self._conn.execute(
                "SELECT label FROM doc_hashes WHERE instance_id = ? AND doc_id = ?",
                (instance_id, doc_id),
            ).fetchone()
        return row[0] if row is not None else None

    def get_extraction_version(self, instance_id: str, doc_id: str) -> ExtractionVersion | None:
        """The fingerprint a doc's current LLM-derived extractions came from
        (ADR-0020), or `None` if the doc is unseen or was last written by a
        run with no prose-extraction concept. Returns the same
        `ExtractionVersion` type `Pipeline.run` is handed, so callers
        compare the two directly instead of re-deriving a tuple."""
        with _LOCK:
            row = self._conn.execute(
                "SELECT prompt_version, model FROM doc_hashes WHERE instance_id = ? AND doc_id = ?",
                (instance_id, doc_id),
            ).fetchone()
        if row is None or row[0] is None or row[1] is None:
            return None
        return ExtractionVersion(prompt_version=row[0], model=row[1])

    def get_config_fingerprint(self, instance_id: str, doc_id: str) -> str | None:
        """What the document was last read with (#172), or `None` if it is
        unseen, was recorded before fingerprints, or was forgotten."""
        with _LOCK:
            row = self._conn.execute(
                "SELECT config_fingerprint FROM doc_hashes WHERE instance_id = ? AND doc_id = ?",
                (instance_id, doc_id),
            ).fetchone()
        return row[0] if row is not None else None

    def forget_config_fingerprint(self, instance_id: str, doc_id: str) -> None:
        """Has the next run read the document again, whatever its config."""
        with _LOCK, self._conn:
            self._conn.execute(
                "UPDATE doc_hashes SET config_fingerprint = NULL WHERE instance_id = ? AND doc_id = ?",
                (instance_id, doc_id),
            )

    def config_fingerprints(self, instance_id: str) -> set[str]:
        """What the Instance's documents were last read with."""
        with _LOCK:
            rows = self._conn.execute(
                "SELECT DISTINCT h.config_fingerprint FROM doc_hashes h "
                "LEFT JOIN doc_states s ON s.instance_id = h.instance_id AND s.doc_id = h.doc_id "
                # One that failed keeps the old one, whatever a run does.
                "WHERE h.instance_id = ? AND h.config_fingerprint IS NOT NULL AND s.error IS NULL",
                (instance_id,),
            ).fetchall()
        return {row[0] for row in rows}

    def delete_hash(self, instance_id: str, doc_id: str) -> None:
        with _LOCK, self._conn:
            self._conn.execute(
                "DELETE FROM doc_hashes WHERE instance_id = ? AND doc_id = ?",
                (instance_id, doc_id),
            )
            _forget_state(self._conn, instance_id, doc_id)

    def labels(self, doc_ids: Collection[str]) -> dict[str, str]:
        """What each document is called, for those with a recorded label.
        Instances that share a document id (#105) may differ; one is picked."""
        with _LOCK:
            rows = self._conn.execute(
                "SELECT doc_id, MIN(label) FROM doc_hashes "
                "WHERE label IS NOT NULL AND doc_id IN (SELECT value FROM json_each(?)) "
                "GROUP BY doc_id",
                (json.dumps(list(doc_ids)),),
            ).fetchall()
        return {row[0]: row[1] for row in rows}

    def doc_ids_for_instance(self, instance_id: str) -> set[str]:
        with _LOCK:
            rows = self._conn.execute(
                "SELECT doc_id FROM doc_hashes WHERE instance_id = ?",
                (instance_id,),
            ).fetchall()
        return {row[0] for row in rows}


class CorrectionStore:
    """The `corrections` table (spec §6.4): one row per human change on the
    graph canvas, kept for per-rule correction rates, and read by ingestion
    as the list of tombstoned edges (ADR-0010)."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def log(
        self,
        action: str,
        rel_type: str,
        from_node_id: str,
        to_node_id: str,
        originating_rule_id: str | None,
        timestamp: str,
    ) -> None:
        """`action` is create, retype or delete. For a retype, `rel_type` is
        the type being replaced."""
        with _LOCK, self._conn:
            self._conn.execute(
                "INSERT INTO corrections "
                "(timestamp, action, rel_type, from_node_id, to_node_id, originating_rule_id) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (timestamp, action, rel_type, from_node_id, to_node_id, originating_rule_id),
            )

    def tombstoned_edges(self) -> set[tuple[str, str, str]]:
        """(from, type, to) of every edge whose latest correction removed it,
        by deleting or retyping it. Creating it again lifts the tombstone."""
        with _LOCK:
            rows = self._conn.execute(
                "SELECT from_node_id, rel_type, to_node_id FROM corrections "
                "WHERE action IN ('delete', 'retype') AND id IN ("
                "SELECT MAX(id) FROM corrections GROUP BY from_node_id, rel_type, to_node_id)"
            ).fetchall()
        return {(row[0], row[1], row[2]) for row in rows}


class DuplicateInstanceError(Exception):
    """Raised by `InstanceStore.create_instance` and `update_instance` when an instance with the
    identical (source_type, source_path, sinks) tuple already exists
    (ADR-0025) — the API layer turns this into a 409. `existing_instance_id`
    names the instance that already owns the tuple, so the UI can point to
    it (#75)."""

    def __init__(self, message: str, existing_instance_id: str | None) -> None:
        super().__init__(message)
        self.existing_instance_id = existing_instance_id


@dataclass(frozen=True)
class OutcomeCounts:
    """How many documents a job left with each `DocOutcome`."""

    updated: int = 0
    skipped: int = 0
    removed: int = 0
    failed: int = 0


@dataclass(frozen=True)
class InstanceRow:
    """One `instances` row (ADR-0025), plus the job-history summary fields
    `list_instances`/`get_instance` compute alongside it so the Instances
    page (spec §9) doesn't need a second round trip per row."""

    id: str
    name: str
    source_type: str
    source_path: str
    sinks: list[str]
    created_at: str
    updated_at: str
    job_count: int
    last_status: JobStatusValue | None
    last_run_at: str | None
    last_config_id: str | None
    last_job_outcomes: OutcomeCounts | None


# Shared by `get_instance`/`list_instances`: each instance's job count and
# its most recent job's status/timestamp/config, computed the same way in
# both so a row read singly and a row read as part of a list never disagree.
# `last_config_id` is "config in use" (spec §9's Instances list column) —
# config is deliberately not part of instance identity (ADR-0025), so this
# is the only place an instance's current config comes from.
_INSTANCE_JOB_SUMMARY_COLUMNS = """
    (SELECT COUNT(*) FROM jobs j WHERE j.instance_id = i.id) AS job_count,
    (SELECT j.status FROM jobs j WHERE j.instance_id = i.id
     ORDER BY j.created_at DESC, j.id DESC LIMIT 1) AS last_status,
    (SELECT j.created_at FROM jobs j WHERE j.instance_id = i.id
     ORDER BY j.created_at DESC, j.id DESC LIMIT 1) AS last_run_at,
    (SELECT j.config_id FROM jobs j WHERE j.instance_id = i.id
     ORDER BY j.created_at DESC, j.id DESC LIMIT 1) AS last_config_id,
    (SELECT j.result FROM jobs j WHERE j.instance_id = i.id
     ORDER BY j.created_at DESC, j.id DESC LIMIT 1) AS last_result
"""


_SOURCE_LABELS = {
    "obsidian": "Obsidian vault",
    "docx": "Documents folder",
    "azure_devops": "Azure DevOps project",
    "git": "Git repository",
}


def auto_instance_name(source_type: str, source_path: str) -> str:
    """What an Instance is called when nobody names it."""
    label = _SOURCE_LABELS.get(source_type, source_type)
    base = os.path.basename(source_path.rstrip("/\\")) or source_path
    return f"{label} — {base}"


def _same_folder_form(path: str) -> str:
    """What two spellings of one folder share. POSIX keeps a doubled leading
    slash, which `canonical_path` therefore does too."""
    folder = canonical_path(path)
    return folder[1:] if folder.startswith("//") else folder


def _names_one_folder(path: str, other: str) -> bool:
    """Whether two source paths are one folder. Judged by their text, but `..`
    after a symlink leads elsewhere than the text says, so with `..` the file
    system has to agree."""
    if _same_folder_form(path) != _same_folder_form(other):
        return False
    if os.pardir not in Path(path).parts + Path(other).parts:
        return True
    try:
        return os.path.samefile(path, other)
    except OSError:
        return False


class InstanceStore:
    """The `instances` table (ADR-0025) — a catalog of source+sink recipes,
    never a partition of the graph itself (see spec §6.6). Deleting an
    instance removes only this bookkeeping and its `jobs` rows (via the
    `ON DELETE CASCADE` on `jobs.instance_id`); it never touches
    Neo4j/Chroma."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def create_instance(
        self,
        instance_id: str,
        name: str,
        source_type: str,
        source_path: str,
        sinks: list[str],
        created_at: str,
        *,
        resolve_stored: bool = True,
    ) -> None:
        """`resolve_stored=False` is for a caller outside the server, whose
        working folder a stored relative path wasn't written against."""
        sinks_json = json.dumps(sorted(sinks))
        with _LOCK:
            twin = self._at_same_folder(source_type, source_path, sinks_json, resolve_stored=resolve_stored)
            if twin is not None:
                raise self._duplicate(source_type, source_path, sinks, twin)
            try:
                with self._conn:
                    self._conn.execute(
                        "INSERT INTO instances "
                        "(id, name, source_type, source_path, sinks, created_at, updated_at) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (instance_id, name, source_type, source_path, sinks_json, created_at, created_at),
                    )
            except sqlite3.IntegrityError as exc:
                if "UNIQUE" in str(exc):
                    existing = self._conn.execute(
                        "SELECT id FROM instances WHERE source_type = ? AND source_path = ? AND sinks = ?",
                        (source_type, source_path, sinks_json),
                    ).fetchone()
                    raise self._duplicate(
                        source_type, source_path, sinks, existing[0] if existing else None
                    ) from exc
                raise

    def _duplicate(
        self, source_type: str, source_path: str, sinks: list[str], twin: str | None
    ) -> DuplicateInstanceError:
        """Names the Instance that has the folder, and how to point it at another
        one, since a failed first run leaves it behind (#139). Called with the
        lock held."""
        message = f"A source for {source_type!r} at {source_path!r} with sinks {sorted(sinks)!r} already exists"
        row = (
            self._conn.execute("SELECT name FROM instances WHERE id = ?", (twin,)).fetchone()
            if twin is not None
            else None
        )
        if row is not None:
            message += f": {row[0]!r}. Run it, or use Change folder on it to point it at another folder"
        return DuplicateInstanceError(message, twin)

    def _at_same_folder(
        self,
        source_type: str,
        source_path: str,
        sinks_json: str,
        *,
        excluding: str | None = None,
        resolve_stored: bool = True,
    ) -> str | None:
        """The Instance of this folder under any spelling (ADR-0025): the one
        with this very spelling if there is one, else the oldest. None for a
        source that isn't a folder. Called with the lock held."""
        if source_type not in FOLDER_SOURCES:
            return None
        rows = self._conn.execute(
            "SELECT id, source_path FROM instances WHERE source_type = ? AND sinks = ? AND id IS NOT ? "
            "ORDER BY created_at, id",
            (source_type, sinks_json, excluding),
        ).fetchall()
        same = [
            (row[0], row[1])
            for row in rows
            if (resolve_stored or os.path.isabs(row[1])) and _names_one_folder(row[1], source_path)
        ]
        for instance_id, path in same:
            if path == source_path:
                return str(instance_id)
        return str(same[0][0]) if same else None

    def get_or_create_instance(
        self, source_type: str, source_path: str, sinks: list[str], created_at: str
    ) -> str:
        """The id of the Instance with this identity (ADR-0025), created under
        its automatic name if there is none. For callers with no instance id
        of their own (`cli.py ingest --db`)."""
        instance_id = uuid.uuid4().hex
        try:
            self.create_instance(
                instance_id,
                auto_instance_name(source_type, source_path),
                source_type,
                source_path,
                sinks,
                created_at,
                resolve_stored=False,
            )
        except DuplicateInstanceError as exc:
            if exc.existing_instance_id is None:
                raise
            return exc.existing_instance_id
        return instance_id

    def exists(self, instance_id: str) -> bool:
        """Without the job summary `get_instance` reads through every result for."""
        with _LOCK:
            row = self._conn.execute("SELECT 1 FROM instances WHERE id = ?", (instance_id,)).fetchone()
        return row is not None

    def get_instance(self, instance_id: str) -> InstanceRow | None:
        with _LOCK:
            row = self._conn.execute(
                "SELECT i.id, i.name, i.source_type, i.source_path, i.sinks, "
                f"i.created_at, i.updated_at, {_INSTANCE_JOB_SUMMARY_COLUMNS} "
                "FROM instances i WHERE i.id = ?",
                (instance_id,),
            ).fetchone()
        return self._row_to_instance(row) if row is not None else None

    def list_instances(self) -> list[InstanceRow]:
        """Most-recently-run first (spec §9); instances with no runs yet
        sort by `created_at` instead, since they have no run to sort by."""
        with _LOCK:
            rows = self._conn.execute(
                "SELECT i.id, i.name, i.source_type, i.source_path, i.sinks, "
                f"i.created_at, i.updated_at, {_INSTANCE_JOB_SUMMARY_COLUMNS} "
                "FROM instances i "
                "ORDER BY COALESCE(last_run_at, i.created_at) DESC, i.id DESC"
            ).fetchall()
        return [self._row_to_instance(row) for row in rows]

    def update_instance(
        self, instance_id: str, updated_at: str, *, name: str | None = None, source_path: str | None = None
    ) -> None:
        """Changes what is given, together or not at all. A new `source_path`
        (#125) keeps the id, job history and the hash rows of documents written; raises
        `DuplicateInstanceError` if another Instance already has it."""
        with _LOCK:
            if source_path is not None:
                self._refuse_another_instances_folder(instance_id, source_path)
            try:
                with self._conn:
                    before = self._conn.execute(
                        f"SELECT source_type, source_path, source_key, {_WRITES_GRAPH} "
                        "FROM instances i WHERE id = ?",
                        (instance_id,),
                    ).fetchone()
                    self._conn.execute(
                        "UPDATE instances SET name = COALESCE(?, name), "
                        "source_path = COALESCE(?, source_path), updated_at = ? WHERE id = ?",
                        (name, source_path, updated_at, instance_id),
                    )
                    if (
                        source_path is not None
                        and before is not None
                        and canonical_path(before[1]) != canonical_path(source_path)
                    ):
                        # What was claimed and never written isn't the new
                        # folder's to remove. A moved folder writes what it
                        # still has under the same ids.
                        self._conn.execute(
                            "DELETE FROM doc_hashes WHERE instance_id = ? AND content_hash = ?",
                            (instance_id, _CLAIMED),
                        )
                    if source_path is not None and before is not None and before[2] is not None and before[3]:
                        self._move_key(before[0], before[1], source_path, before[2])
            except sqlite3.IntegrityError as exc:
                if "UNIQUE" not in str(exc):
                    raise
                existing = self._conn.execute(
                    "SELECT other.id FROM instances other JOIN instances mine "
                    "ON other.source_type = mine.source_type AND other.sinks = mine.sinks "
                    "WHERE mine.id = ? AND other.source_path = ?",
                    (instance_id, source_path),
                ).fetchone()
                raise DuplicateInstanceError(
                    f"A source for {source_path!r} with the same type and sinks already exists",
                    existing[0] if existing else None,
                ) from exc

    def _refuse_another_instances_folder(self, instance_id: str, source_path: str) -> None:
        """Respelling its own folder is fine, also where an earlier version let
        another Instance have it too. Called with the lock held."""
        mine = self._conn.execute(
            "SELECT source_type, source_path, sinks FROM instances WHERE id = ?", (instance_id,)
        ).fetchone()
        if mine is None or _names_one_folder(mine[1], source_path):
            return
        twin = self._at_same_folder(mine[0], source_path, mine[2], excluding=instance_id)
        if twin is not None:
            raise DuplicateInstanceError(
                f"A source for {source_path!r} with the same type and sinks already exists", twin
            )

    def _move_key(self, source_type: str, old_path: str, new_path: str, key: str) -> None:
        """The remembered key follows the folder (ADR-0044). The old path
        keeps it only while another Instance is still there. Called for an
        Instance that writes to the graph, inside `update_instance`'s
        transaction, with the lock held."""
        old = canonical_path(old_path)
        others = self._conn.execute(
            f"SELECT source_path FROM instances i WHERE source_type = ? AND {_WRITES_GRAPH}",
            (source_type,),
        ).fetchall()
        if not any(canonical_path(row[0]) == old for row in others):
            self._conn.execute(
                "DELETE FROM source_keys WHERE source_type = ? AND source_path = ?", (source_type, old)
            )
        self._conn.execute(
            "INSERT OR REPLACE INTO source_keys VALUES (?, ?, ?)",
            (source_type, canonical_path(new_path), key),
        )

    def delete_instance(self, instance_id: str) -> None:
        """Catalog-only (ADR-0025): removes this instance's bookkeeping row
        and its `doc_hashes` rows. Its `jobs` history rows go with it via
        `ON DELETE CASCADE` on `jobs.instance_id` (enforced — `connect()` sets
        `PRAGMA foreign_keys = ON`), not a second manual delete here. Never issues a Neo4j/Chroma
        write or delete — the graph/vector data those jobs wrote is left
        exactly as-is, untagged and unattributed, same as any orphaned
        content."""
        with _LOCK, self._conn:
            self._conn.execute("DELETE FROM doc_hashes WHERE instance_id = ?", (instance_id,))
            self._conn.execute("DELETE FROM doc_states WHERE instance_id = ?", (instance_id,))
            self._conn.execute("DELETE FROM instances WHERE id = ?", (instance_id,))

    @staticmethod
    def _row_to_instance(row: tuple[object, ...]) -> InstanceRow:
        (
            instance_id,
            name,
            source_type,
            source_path,
            sinks_json,
            created_at,
            updated_at,
            job_count,
            last_status,
            last_run_at,
            last_config_id,
            last_result_json,
        ) = row
        assert isinstance(instance_id, str)
        assert isinstance(name, str)
        assert isinstance(source_type, str)
        assert isinstance(source_path, str)
        assert isinstance(sinks_json, str)
        assert isinstance(created_at, str)
        assert isinstance(updated_at, str)
        assert isinstance(job_count, int)
        assert last_status is None or isinstance(last_status, str)
        assert last_run_at is None or isinstance(last_run_at, str)
        assert last_config_id is None or isinstance(last_config_id, str)
        assert last_result_json is None or isinstance(last_result_json, str)
        return InstanceRow(
            id=instance_id,
            name=name,
            source_type=source_type,
            source_path=source_path,
            sinks=json.loads(sinks_json),
            created_at=created_at,
            updated_at=updated_at,
            job_count=job_count,
            last_status=last_status,  # type: ignore[arg-type]
            last_run_at=last_run_at,
            last_config_id=last_config_id,
            last_job_outcomes=(
                None if last_result_json is None else _count_outcomes(_deserialize_result(last_result_json))
            ),
        )


@dataclass(frozen=True)
class RecordedDocument:
    """One hash row, with the Instance it belongs to."""

    instance_id: str
    name: str
    source_type: str
    source_path: str
    doc_id: str
    label: str | None


@dataclass(frozen=True)
class SplitPlan:
    """Everything `split-ids` will change, as old id -> new id."""

    # The Instances that move to `source_key`, and every one to re-ingest.
    instance_ids: list[str]
    reingest: list[str]
    source_type: str
    source_path: str
    source_key: str
    # Documents and nodes only the moving Instance has, renamed in the graph.
    renamed_docs: dict[str, str]
    renamed_nodes: dict[str, str]
    # Shared ones, which stay: their new ids, for copying tombstones.
    copied: dict[str, str]
    shared_docs: dict[str, str]
    # The documents that had nodes when the plan was made, by old id. The
    # graph it is finished against must still hold them.
    documents_in_graph: list[str]


class SourceKeyStore:
    """Each Instance's source key, and the key remembered for each folder
    (ADR-0044). Paths are compared by their canonical form."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn
        # Held while a key is decided (`app/pipeline/source_keys.py`).
        self.deciding = threading.Lock()

    def key(self, instance_id: str) -> str | None:
        """None until decided."""
        with _LOCK:
            row = self._conn.execute(
                "SELECT source_key FROM instances WHERE id = ?", (instance_id,)
            ).fetchone()
        return None if row is None else row[0]

    def remembered(self, source_type: str, source_path: str) -> str | None:
        path = canonical_path(source_path)
        with _LOCK:
            row = self._conn.execute(
                "SELECT source_key FROM source_keys WHERE source_type = ? AND source_path = ?",
                (source_type, path),
            ).fetchone()
        return None if row is None else row[0]

    def used_for_another_path(self, key: str, source_type: str, source_path: str) -> bool:
        with _LOCK:
            rows = self._conn.execute(
                f"SELECT source_path FROM instances i WHERE source_type = ? AND source_key = ? "
                f"AND {_WRITES_GRAPH} "
                "UNION SELECT source_path FROM source_keys WHERE source_type = ? AND source_key = ?",
                (source_type, key, source_type, key),
            ).fetchall()
        mine = canonical_path(source_path)
        return any(canonical_path(row[0]) != mine for row in rows)

    def has_hashes(self, instance_id: str) -> bool:
        with _LOCK:
            row = self._conn.execute(
                "SELECT 1 FROM doc_hashes WHERE instance_id = ? LIMIT 1", (instance_id,)
            ).fetchone()
        return row is not None

    def claimed(self, doc_ids: Collection[str]) -> set[str]:
        """Those of `doc_ids` that hash rows record, of any Instance that
        writes to the graph."""
        with _LOCK:
            rows = self._conn.execute(
                "SELECT DISTINCT h.doc_id FROM doc_hashes h JOIN instances i ON i.id = h.instance_id "
                f"WHERE h.doc_id IN (SELECT value FROM json_each(?)) AND {_WRITES_GRAPH}",
                (json.dumps(list(doc_ids)),),
            ).fetchall()
        return {row[0] for row in rows}

    def recorded_documents(self) -> list[RecordedDocument]:
        """Those of Instances that write to the graph."""
        with _LOCK:
            rows = self._conn.execute(
                "SELECT i.id, i.name, i.source_type, i.source_path, h.doc_id, h.label "
                "FROM doc_hashes h JOIN instances i ON i.id = h.instance_id "
                f"WHERE {_WRITES_GRAPH} ORDER BY i.id, h.doc_id"
            ).fetchall()
        return [RecordedDocument(*row) for row in rows]

    def incomplete_instances(self, source_types: Collection[str]) -> list[tuple[str, str]]:
        """(name, why) for each unkeyed Instance, writing to the graph, whose
        hash rows may not show every document its folder has there."""
        with _LOCK:
            instances = self._conn.execute(
                "SELECT id, name, source_type, source_path, source_key, "
                "(SELECT status FROM jobs j WHERE j.instance_id = i.id "
                " ORDER BY j.created_at DESC, j.id DESC LIMIT 1), "
                "(SELECT result FROM jobs j WHERE j.instance_id = i.id "
                " ORDER BY j.created_at DESC, j.id DESC LIMIT 1) "
                f"FROM instances i WHERE {_WRITES_GRAPH} ORDER BY name, id"
            ).fetchall()
            recorded: dict[str, set[str]] = {}
            for instance_id, doc_id in self._conn.execute("SELECT instance_id, doc_id FROM doc_hashes"):
                recorded.setdefault(instance_id, set()).add(doc_id)
        incomplete = []
        for instance_id, name, source_type, source_path, key, status, result in instances:
            rows = recorded.get(instance_id, set())
            if source_type not in source_types:
                continue
            if key is None and not rows:
                # Never run, but an unkeyed Instance was at this folder before.
                if self.remembered(source_type, source_path) == "":
                    incomplete.append((name, "not run since its folder was last recorded"))
                continue
            # With no job there is nothing to go by: `cli.py` records none.
            if key or status is None:
                continue
            found = [] if result is None else _deserialize_result(result).doc_statuses
            unrecorded = [
                s.label or s.doc_id for s in found if s.outcome == "failed" and s.doc_id not in rows
            ]
            if status != "completed":
                incomplete.append((name, f"its last run was {status}"))
            elif unrecorded:
                incomplete.append((name, f"its last run failed on {', '.join(unrecorded[:5])}"))
            # The upgrade from v0.1.0 dropped every row.
            elif not rows and any(s.outcome != "removed" for s in found):
                incomplete.append((name, "none of its documents is recorded"))
        return incomplete

    def has_running_job(self) -> bool:
        with _LOCK:
            row = self._conn.execute(
                "SELECT 1 FROM jobs WHERE status IN ('pending', 'running') LIMIT 1"
            ).fetchone()
        return row is not None

    def pending_split(self) -> SplitPlan | None:
        with _LOCK:
            row = self._conn.execute("SELECT plan FROM id_splits").fetchone()
        return None if row is None else SplitPlan(**json.loads(row[0]))

    def save_split(self, plan: SplitPlan) -> None:
        with _LOCK, self._conn:
            self._conn.execute(
                "INSERT OR REPLACE INTO id_splits (id, plan) VALUES (1, ?)", (json.dumps(asdict(plan)),)
            )

    def finish_split(self, plan: SplitPlan) -> None:
        """The records' side of a split, all or nothing, including forgetting
        the plan. Run after the graph is renamed."""
        renames = {**plan.renamed_docs, **plan.shared_docs}
        # A renamed document may have no node just now, with tombstones against
        # the id its node will have again.
        ids = {**plan.renamed_docs, **plan.renamed_nodes, **plan.copied}
        with _LOCK, self._conn:
            for instance_id in plan.instance_ids:
                for old, new in renames.items():
                    for table in ("doc_hashes", "doc_states"):
                        self._conn.execute(
                            f"UPDATE {table} SET doc_id = ? WHERE instance_id = ? AND doc_id = ?",
                            (new, instance_id, old),
                        )
                self._conn.execute(
                    "UPDATE instances SET source_key = ? WHERE id = ?", (plan.source_key, instance_id)
                )
            # No content hash is empty, so every document is written again.
            # The rows stay, so none is taken for removed.
            # A claim stays one: its document was never written.
            for instance_id in plan.reingest:
                self._conn.execute(
                    "UPDATE doc_hashes SET content_hash = '' WHERE instance_id = ? AND content_hash != ?",
                    (instance_id, _CLAIMED),
                )
            rows = self._conn.execute(
                "SELECT id, timestamp, action, rel_type, from_node_id, to_node_id, originating_rule_id "
                "FROM corrections ORDER BY id"
            ).fetchall()
            for row_id, timestamp, action, rel_type, from_id, to_id, rule_id in rows:
                new_from, new_to = ids.get(from_id, from_id), ids.get(to_id, to_id)
                if from_id in plan.copied or to_id in plan.copied:
                    # The other folder's copy keeps the original.
                    self._conn.execute(
                        "INSERT INTO corrections (timestamp, action, rel_type, from_node_id, "
                        "to_node_id, originating_rule_id) VALUES (?, ?, ?, ?, ?, ?)",
                        (timestamp, action, rel_type, new_from, new_to, rule_id),
                    )
                elif (new_from, new_to) != (from_id, to_id):
                    self._conn.execute(
                        "UPDATE corrections SET from_node_id = ?, to_node_id = ? WHERE id = ?",
                        (new_from, new_to, row_id),
                    )
            self._conn.execute(
                "INSERT OR REPLACE INTO source_keys VALUES (?, ?, ?)",
                (plan.source_type, canonical_path(plan.source_path), plan.source_key),
            )
            self._conn.execute("DELETE FROM id_splits")

    def claim(self, instance_id: str, labels: dict[str, str], updated_at: str) -> None:
        """Records hash rows for content the Instance takes over (doc id ->
        label), before it writes any of it, so no other adopts it."""
        with _LOCK, self._conn:
            self._conn.executemany(
                "INSERT OR IGNORE INTO doc_hashes (instance_id, doc_id, content_hash, updated_at, label) "
                "VALUES (?, ?, ?, ?, ?)",
                [(instance_id, doc_id, _CLAIMED, updated_at, label) for doc_id, label in labels.items()],
            )

    def assign(
        self, instance_id: str, source_type: str, source_path: str, key: str, *, remember: bool = True
    ) -> None:
        """Stores the Instance's key and, with `remember`, records it as the
        folder's."""
        path = canonical_path(source_path)
        with _LOCK, self._conn:
            self._conn.execute("UPDATE instances SET source_key = ? WHERE id = ?", (key, instance_id))
            if remember:
                self._conn.execute(
                    "INSERT OR REPLACE INTO source_keys VALUES (?, ?, ?)", (source_type, path, key)
                )


JobStatusValue = Literal["pending", "running", "completed", "failed", "cancelled"]
# Why a failed job failed, where the UI offers a way on (#139): the source
# folder doesn't exist, it has no documents where the Instance has some, or
# uploaded files are gone from it (#212).
JobErrorCode = Literal["source_not_found", "empty_source", "files_missing"]


@dataclass(frozen=True)
class JobRow:
    """One `jobs` row, as read back by `JobStore` — `result` is `None`
    until the job has processed at least one doc (see `record_progress`)
    or reached a terminal status (see `complete_job`)."""

    id: str
    instance_id: str
    source_type: str
    source_path: str
    sinks: list[str]
    config_id: str
    status: JobStatusValue
    progress: float
    result: JobResult | None
    error: str | None
    created_at: str
    updated_at: str
    error_code: JobErrorCode | None = None


def _serialize_result(result: JobResult) -> str:
    return json.dumps(
        {
            "doc_statuses": [asdict(s) for s in result.doc_statuses],
            "orphans": [asdict(o) for o in result.orphans],
            "warnings": result.warnings,
        }
    )


def _deserialize_result(raw: str) -> JobResult:
    data = json.loads(raw)
    return JobResult(
        doc_statuses=[DocStatus(**s) for s in data["doc_statuses"]],
        orphans=[OrphanFlag(**o) for o in data["orphans"]],
        # Absent from results saved before #196.
        warnings=data.get("warnings", []),
    )


def _count_outcomes(result: JobResult) -> OutcomeCounts:
    counts = Counter(s.outcome for s in result.doc_statuses)
    return OutcomeCounts(
        updated=counts["updated"],
        skipped=counts["skipped"],
        removed=counts["removed"],
        failed=counts["failed"],
    )


class JobStore:
    """The `jobs` table (spec §8), behind the narrow create/update/read
    surface the Jobs API and `JobRunner` need — mirrors `HashStore`'s shape
    so job history gets the same Protocol-able seam instead of raw SQL
    scattered across the API layer.
    """

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def create_job(
        self,
        job_id: str,
        instance_id: str,
        source_type: str,
        source_path: str,
        sinks: list[str],
        config_id: str,
        created_at: str,
    ) -> None:
        """`instance_id` (ADR-0025) is the instance this job belongs to —
        `source_type`/`source_path`/`sinks` are still passed explicitly
        (rather than looked up from the instance here) so `JobRunner`/tests
        that only care about run mechanics don't need an `InstanceStore`
        round trip; the Jobs API resolves them from the instance before
        calling this.

        A source that has a job is never removed as unrun (#213)."""
        with _LOCK, self._conn:
            self._conn.execute("UPDATE upload_sources SET remove_if_unrun = 0 WHERE instance_id = ?", (instance_id,))
            self._conn.execute(
                "INSERT INTO jobs "
                "(id, instance_id, source_type, source_path, sinks, config_id, status, progress, "
                "result, error, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, 'pending', 0.0, NULL, NULL, ?, ?)",
                (
                    job_id,
                    instance_id,
                    source_type,
                    source_path,
                    json.dumps(sorted(sinks)),  # same canonical form InstanceStore uses
                    config_id,
                    created_at,
                    created_at,
                ),
            )

    def mark_running(self, job_id: str, updated_at: str) -> None:
        with _LOCK, self._conn:
            self._conn.execute(
                "UPDATE jobs SET status = 'running', updated_at = ? WHERE id = ?",
                (updated_at, job_id),
            )

    def record_progress(self, job_id: str, progress: float, updated_at: str) -> None:
        with _LOCK, self._conn:
            self._conn.execute(
                "UPDATE jobs SET progress = ?, updated_at = ? WHERE id = ?",
                (progress, updated_at, job_id),
            )

    def complete_job(
        self, job_id: str, status: JobStatusValue, result: JobResult, updated_at: str
    ) -> None:
        """Terminal write for a run that finished (`completed`) or was
        stopped via `should_cancel` (`cancelled`). Progress is left as
        whatever the last `record_progress` call set — a cancelled job's
        progress legitimately stays below 1.0, reflecting where it stopped.
        """
        with _LOCK, self._conn:
            self._conn.execute(
                "UPDATE jobs SET status = ?, result = ?, error = NULL, updated_at = ? WHERE id = ?",
                (status, _serialize_result(result), updated_at, job_id),
            )

    def fail_job(
        self, job_id: str, error: str, updated_at: str, error_code: JobErrorCode | None = None
    ) -> None:
        """Terminal write for a run that raised outside `Pipeline.run`'s own
        per-doc error handling (e.g. an unresolvable source/sink/config) —
        distinct from a per-doc "failed" `DocStatus`, which is a normal
        outcome captured in `result` via `complete_job` instead."""
        with _LOCK, self._conn:
            self._conn.execute(
                "UPDATE jobs SET status = 'failed', error = ?, error_code = ?, updated_at = ? WHERE id = ?",
                (error, error_code, updated_at, job_id),
            )

    def fail_unfinished_jobs(self, error: str, updated_at: str) -> None:
        """Fails every job still marked pending or running. Only for a server
        that is starting, which is running none of them (#127); not for
        `connect()`, since `cli.py` opens the database beside a live server."""
        with _LOCK, self._conn:
            self._conn.execute(
                "UPDATE jobs SET status = 'failed', error = ?, updated_at = ? "
                "WHERE status IN ('pending', 'running')",
                (error, updated_at),
            )

    def get_job(self, job_id: str) -> JobRow | None:
        with _LOCK:
            row = self._conn.execute(
                "SELECT id, instance_id, source_type, source_path, sinks, config_id, status, "
                "progress, result, error, created_at, updated_at, error_code FROM jobs WHERE id = ?",
                (job_id,),
            ).fetchone()
        return self._row_to_job(row) if row is not None else None

    def list_jobs(
        self, limit: int = 20, offset: int = 0, instance_id: str | None = None
    ) -> tuple[list[JobRow], int]:
        """Most-recent-first job history (spec §8), with a total count so
        callers can build pagination metadata without a second round trip.
        `instance_id` (ADR-0026) scopes history to one instance, for the
        Instances detail page."""
        where = " WHERE instance_id = ?" if instance_id is not None else ""
        params = (instance_id,) if instance_id is not None else ()
        # Held across both, so the total matches the page.
        with _LOCK:
            total = self._conn.execute(f"SELECT COUNT(*) FROM jobs{where}", params).fetchone()[0]
            rows = self._conn.execute(
                "SELECT id, instance_id, source_type, source_path, sinks, config_id, status, "
                f"progress, result, error, created_at, updated_at, error_code FROM jobs{where} "
                "ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?",
                (*params, limit, offset),
            ).fetchall()
        return [self._row_to_job(row) for row in rows], total

    @staticmethod
    def _row_to_job(row: tuple[object, ...]) -> JobRow:
        (
            job_id,
            instance_id,
            source_type,
            source_path,
            sinks_json,
            config_id,
            status,
            progress,
            result_json,
            error,
            created_at,
            updated_at,
            error_code,
        ) = row
        assert isinstance(job_id, str)
        assert isinstance(instance_id, str)
        assert isinstance(source_type, str)
        assert isinstance(source_path, str)
        assert isinstance(sinks_json, str)
        assert isinstance(config_id, str)
        assert isinstance(status, str)
        assert isinstance(progress, float)
        assert result_json is None or isinstance(result_json, str)
        assert error is None or isinstance(error, str)
        assert isinstance(created_at, str)
        assert isinstance(updated_at, str)
        assert error_code is None or error_code in ("source_not_found", "empty_source", "files_missing")
        return JobRow(
            id=job_id,
            instance_id=instance_id,
            source_type=source_type,
            source_path=source_path,
            sinks=json.loads(sinks_json),
            config_id=config_id,
            status=status,  # type: ignore[arg-type]
            progress=progress,
            result=_deserialize_result(result_json) if result_json is not None else None,
            error=error,
            created_at=created_at,
            updated_at=updated_at,
            error_code=error_code,
        )
