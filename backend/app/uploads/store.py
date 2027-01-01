"""The uploaded files of upload sources, and the only code that moves them
(#212, ADR-0051).

Under the data folder:

    uploads/<instance id>/<name>.docx    the files a run reads
    uploads-staging/                     uploads not finished
    uploads-removed/<file id>.docx       removed and replaced files, for a while
    uploads-removed/sources/<id>/        the folder of a deleted source

A change is recorded as begun (`upload_ops`) before any file moves, so one a
stopped server left half done can be finished. Nothing else turns a file that
isn't there into a removal: it is reported as missing, and a run removes
nothing until the file is back or somebody removes it.

Every method may block on the disk, and on a run listing the folder: call them
from a worker thread.
"""

from __future__ import annotations

import errno
import hashlib
import json
import os
import re
import shutil
import sqlite3
import threading
import time
import unicodedata
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

from app.jobs.store import CONNECTION_LOCK
from app.pipeline.sources.ids import canonical_path
from app.pipeline.sources.base import SourceNotFoundError, SourceUnavailableError
from app.pipeline.types import SourceDoc
from app.uploads.errors import UploadRefused
from app.uploads.names import name_key, safe_name

Clock = Callable[[], datetime]
Action = Literal["uploaded", "replaced", "removed", "restored", "deleted source"]

MB = 1024 * 1024


class MissingFilesError(SourceUnavailableError):
    """Files the records say were uploaded aren't in the folder."""


@dataclass(frozen=True)
class UploadLimits:
    max_file: int = 25 * MB
    # Files in one go, which only the page can tell: each is its own request.
    max_files: int = 200
    # Every source's files, the removed ones still kept among them.
    max_total: int = 2000 * MB
    max_unpacked: int = 200 * MB
    max_xml: int = 50 * MB
    max_in_flight: int = 8
    keep_days: int = 30
    # How long a source Add source made and nobody ran is left alone (#213).
    unrun_days: int = 30
    log_days: int = 90


@dataclass(frozen=True)
class UploadedFile:
    id: str
    instance_id: str
    name: str
    size: int
    md5: str
    uploaded_at: str
    removed_at: str | None = None
    removed_why: str | None = None


@dataclass(frozen=True)
class LogEntry:
    time: str
    action: str
    name: str


_COLUMNS = "id, instance_id, name, size, md5, uploaded_at, removed_at, removed_why"


def _md5(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "md5").hexdigest()


def _replace(source: Path, target: Path) -> None:
    """`os.replace`, waiting a moment where Windows refuses because a run has
    the file open."""
    for attempt in range(20):
        try:
            os.replace(source, target)
            return
        except PermissionError:
            if attempt == 19:
                raise
            time.sleep(0.1)


def _sync_folder(folder: Path) -> None:
    """Puts a folder's new and removed names on the disk, so a power cut can't
    leave a change recorded without its file. Windows has no such call."""
    if os.name == "nt":
        return
    descriptor = os.open(folder, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _keep(path: Path, kept: Path) -> None:
    """A second copy of `path` at `kept`, whole or not at all."""
    try:
        os.link(path, kept)
    except OSError:
        # A file system without hard links.
        partial = kept.with_suffix(".part")
        try:
            shutil.copyfile(path, partial)
            os.replace(partial, kept)
        finally:
            partial.unlink(missing_ok=True)


class UploadStore:
    def __init__(
        self,
        conn: sqlite3.Connection,
        data_dir: str | Path,
        limits: UploadLimits = UploadLimits(),
        clock: Clock = lambda: datetime.now(UTC),
    ) -> None:
        self._conn = conn
        self.data_dir = Path(data_dir).resolve()
        self.limits = limits
        self.now = clock
        self.root = self.data_dir / "uploads"
        self.staging = self.data_dir / "uploads-staging"
        self.removed_root = self.data_dir / "uploads-removed"
        # Held while files move and while a run lists them. One for every
        # source: the total size limit is across them all.
        self._lock = threading.RLock()

    # --- rows ---------------------------------------------------------------

    def _rows(self, sql: str, params: tuple[object, ...] = ()) -> list[Any]:
        with CONNECTION_LOCK:
            return self._conn.execute(sql, params).fetchall()

    def _write(self, sql: str, params: tuple[object, ...] = ()) -> None:
        with CONNECTION_LOCK, self._conn:
            self._conn.execute(sql, params)

    def _files(self, where: str, params: tuple[object, ...]) -> list[UploadedFile]:
        return [UploadedFile(*row) for row in self._rows(f"SELECT {_COLUMNS} FROM upload_files {where}", params)]

    def folder(self, instance_id: str) -> Path:
        return self.root / instance_id

    def _kept(self, file_id: str) -> Path:
        return self.removed_root / f"{file_id}.docx"

    def is_upload_source(self, instance_id: str) -> bool:
        return bool(self._rows("SELECT 1 FROM upload_sources WHERE instance_id = ?", (instance_id,)))

    def source_ids(self) -> list[str]:
        return [row[0] for row in self._rows("SELECT instance_id FROM upload_sources")]

    def live(self, instance_id: str) -> list[UploadedFile]:
        return self._files("WHERE instance_id = ? AND removed_at IS NULL ORDER BY name", (instance_id,))

    def removed(self, instance_id: str) -> list[UploadedFile]:
        """Those that can still be restored, the latest first."""
        return self._files(
            "WHERE instance_id = ? AND removed_at > ? ORDER BY removed_at DESC, name",
            (instance_id, self._expired_before()),
        )

    def expires_at(self, removed_at: str) -> str:
        return (datetime.fromisoformat(removed_at) + timedelta(days=self.limits.keep_days)).isoformat()

    def _expired_before(self) -> str:
        return (self.now() - timedelta(days=self.limits.keep_days)).isoformat()

    def clash(self, instance_id: str, name: str) -> UploadedFile | None:
        """The file a file called `name` would replace."""
        found = self._files(
            "WHERE instance_id = ? AND name_key = ? AND removed_at IS NULL", (instance_id, name_key(name))
        )
        return found[0] if found else None

    def in_use(self, instance_id: str, name: str) -> UploadedFile | None:
        """The file a file called `name` would replace. One that is missing from
        the folder is nothing to keep or ask about."""
        found = self.clash(instance_id, name)
        return found if found and found.id not in {f.id for f in self.missing(instance_id)} else None

    def present(self, instance_id: str) -> list[UploadedFile]:
        gone = {f.id for f in self.missing(instance_id)}
        return [f for f in self.live(instance_id) if f.id not in gone]

    def hide_paths(self, text: str) -> str:
        """`text` with an upload source's folder said as what it holds: messages
        are read on other machines (#212)."""
        # Also as Python prints a Windows path inside a quoted string.
        for root in (str(self.root), str(self.root).replace("\\", "\\\\")):
            folder = re.escape(root) + r"(?:\\+|/)[0-9a-f]{32}"
            # A file in it is named by what follows.
            text = re.sub(folder + r"(?:\\+|/)", "", text)
            text = re.sub(f"'{folder}'|{folder}", "this source's uploaded files", text)
        return text

    def total_bytes(self) -> int:
        row = self._rows(
            "SELECT COALESCE((SELECT SUM(size) FROM upload_files), 0) "
            "+ COALESCE((SELECT SUM(size) FROM upload_deleted), 0)"
        )
        return int(row[0][0])

    def full(self) -> UploadRefused:
        return UploadRefused(
            f"The server keeps at most {self.limits.max_total // MB} MB of uploaded files, removed ones "
            f"included for {self.limits.keep_days} days, and that is reached. "
            "Whoever runs the server can raise KNOTLORE_UPLOAD_MAX_TOTAL_MB.",
            status=413,
        )

    def log(self, instance_id: str, limit: int = 50) -> list[LogEntry]:
        """What happened and when. The addresses are for whoever runs the server."""
        return [
            LogEntry(*row)
            for row in self._rows(
                "SELECT time, action, name FROM upload_log WHERE instance_id = ? ORDER BY rowid DESC LIMIT ?",
                (instance_id, limit),
            )
        ]

    def _log(self, action: Action, instance_id: str, name: str, address: str) -> None:
        self._conn.execute(
            "INSERT INTO upload_log (time, action, instance_id, name, address) VALUES (?, ?, ?, ?, ?)",
            (self.now().isoformat(), action, instance_id, name, address),
        )

    # --- what a run has still to read -------------------------------------

    def _changed(self, instance_id: str) -> None:
        """In the caller's transaction."""
        self._conn.execute(
            "UPDATE upload_sources SET changes = changes + 1, active_at = ? WHERE instance_id = ?",
            (self.now().isoformat(), instance_id),
        )

    def changes(self, instance_id: str) -> tuple[int, int]:
        """(changes so far, how many of them a run has read)."""
        row = self._rows("SELECT changes, changes_read FROM upload_sources WHERE instance_id = ?", (instance_id,))
        return (row[0][0], row[0][1]) if row else (0, 0)

    def mark_read(self, instance_id: str, changes: int) -> None:
        self._write(
            "UPDATE upload_sources SET changes_read = MAX(changes_read, ?) WHERE instance_id = ?",
            (changes, instance_id),
        )

    # --- changes ------------------------------------------------------------

    def overlaps(self, path: str) -> bool:
        """Whether a folder source at `path` would read uploaded files: it is in
        one of the folders that hold them, or one of them is in it. However
        either is spelt."""

        def resolved(folder: str | Path) -> str:
            return canonical_path(os.path.realpath(folder)).rstrip(os.sep) + os.sep

        given = resolved(path)
        return any(
            given.startswith(held) or held.startswith(given)
            for held in map(resolved, (self.root, self.staging, self.removed_root))
        )

    def create_source(self, instance_id: str, *, remove_if_unrun: bool = False) -> Path:
        folder = self.folder(instance_id)
        folder.mkdir(parents=True, exist_ok=True)
        self._write(
            "INSERT INTO upload_sources (instance_id, remove_if_unrun, active_at) VALUES (?, ?, ?)",
            (instance_id, remove_if_unrun, self.now().isoformat()),
        )
        return folder

    # --- sources nobody ran (#213) -----------------------------------------

    def touch(self, instance_id: str) -> None:
        """Something was done with the source, so its time starts again."""
        self._write(
            "UPDATE upload_sources SET active_at = ? WHERE instance_id = ?", (self.now().isoformat(), instance_id)
        )

    def touch_path(self, path: str) -> None:
        """For a request that names a folder, not a source: rules being
        suggested or tried on its files."""
        given = Path(path)
        if given.parent == self.root:
            self.touch(given.name)

    def keep_source(self, instance_id: str) -> None:
        """A run without a job, such as `cli.py`'s, is a run too."""
        self._write("UPDATE upload_sources SET remove_if_unrun = 0 WHERE instance_id = ?", (instance_id,))

    def removes_at(self, instance_id: str) -> str | None:
        """When the source goes if nothing more happens to it, if it will."""
        rows = self._rows(
            "SELECT active_at FROM upload_sources WHERE instance_id = ? AND remove_if_unrun = 1", (instance_id,)
        )
        if not rows or rows[0][0] is None:
            return None
        return (datetime.fromisoformat(rows[0][0]) + timedelta(days=self.limits.unrun_days)).isoformat()

    def left_unrun(self) -> list[str]:
        cutoff = (self.now() - timedelta(days=self.limits.unrun_days)).isoformat()
        return [
            row[0]
            for row in self._rows(
                "SELECT instance_id FROM upload_sources u WHERE remove_if_unrun = 1 AND active_at <= ? "
                "AND NOT EXISTS (SELECT 1 FROM jobs j WHERE j.instance_id = u.instance_id) "
                "AND NOT EXISTS (SELECT 1 FROM doc_hashes h WHERE h.instance_id = u.instance_id)",
                (cutoff,),
            )
        ]

    @contextmanager
    def unless_changing(self) -> Iterator[bool]:
        """The lock over the files, if nothing holds it: yields whether it does."""
        held = self._lock.acquire(blocking=False)
        try:
            yield held
        finally:
            if held:
                self._lock.release()

    def gone(self, instance_id: str) -> str | None:
        """What became of a source that had uploaded files, while they are kept."""
        rows = self._rows("SELECT deleted_at, why FROM upload_deleted WHERE instance_id = ?", (instance_id,))
        if not rows:
            return None
        deleted_at, why = rows[0]
        what = (
            f"was removed because it wasn't run within {self.limits.unrun_days} days of its last change"
            if why == "unrun"
            else "was deleted"
        )
        until = (datetime.fromisoformat(deleted_at) + timedelta(days=self.limits.keep_days)).date()
        return f"This source {what}. Whoever runs the server can recover its files until {until.isoformat()}."

    def forget_source(self, instance_id: str) -> None:
        """A source that couldn't be created after all."""
        self._write("DELETE FROM upload_sources WHERE instance_id = ?", (instance_id,))
        shutil.rmtree(self.folder(instance_id), ignore_errors=True)

    def new_staging_path(self) -> Path:
        self.staging.mkdir(parents=True, exist_ok=True)
        return self.staging / uuid.uuid4().hex

    def add(
        self, instance_id: str, staged: Path, sent_name: str, *, replace: bool, address: str
    ) -> tuple[UploadedFile, bool]:
        """Moves a checked upload into the source. Returns the file, and whether
        it took another's place."""
        name = safe_name(sent_name)
        size, md5 = staged.stat().st_size, _md5(staged)
        with self._lock:
            self._require_source(instance_id)
            self.finish_operations()
            current = self.clash(instance_id, name)
            if current is not None and not replace and self.in_use(instance_id, name) is not None:
                raise UploadRefused(f"{current.name} is already in this source.", status=409)
            if self.total_bytes() + size > self.limits.max_total:
                raise self.full()
            # The stored spelling stays, so it is the same document (ADR-0044):
            # of the file in use, else of the last one removed.
            before = current or next(
                (f for f in self.removed(instance_id) if name_key(f.name) == name_key(name)), None
            )
            new = UploadedFile(
                uuid.uuid4().hex, instance_id, before.name if before else name, size, md5, self.now().isoformat()
            )
            self._run(
                {
                    "instance_id": instance_id,
                    "out": current.id if current else None,
                    "out_name": current.name if current else None,
                    "incoming": str(staged),
                    "name": new.name,
                    "row": [new.id, size, md5, new.uploaded_at],
                    "action": "replaced" if current else "uploaded",
                    "address": address,
                }
            )
        return new, current is not None

    def remove(self, instance_id: str, file_id: str, *, address: str) -> UploadedFile:
        with self._lock:
            self._require_source(instance_id)
            self.finish_operations()
            found = self._files("WHERE instance_id = ? AND id = ? AND removed_at IS NULL", (instance_id, file_id))
            if not found:
                raise UploadRefused("That file isn't in this source any more.", status=404)
            file = found[0]
            self._run(
                {
                    "instance_id": instance_id,
                    "out": file.id,
                    "out_name": file.name,
                    "incoming": None,
                    "name": file.name,
                    "row": None,
                    "action": "removed",
                    "address": address,
                }
            )
        return file

    def restore(self, instance_id: str, file_id: str, *, replace: bool, address: str) -> UploadedFile:
        with self._lock:
            self._require_source(instance_id)
            self.finish_operations()
            file = next((f for f in self.removed(instance_id) if f.id == file_id), None)
            if file is None or not self._kept(file_id).is_file():
                raise UploadRefused("That file can't be restored any more.", status=404)
            current = self.clash(instance_id, file.name)
            if not replace and self.in_use(instance_id, file.name) is not None:
                raise UploadRefused(f"{file.name} is already in this source.", status=409)
            self._run(
                {
                    "instance_id": instance_id,
                    "out": current.id if current else None,
                    "out_name": current.name if current else None,
                    "incoming": str(self._kept(file_id)),
                    "name": file.name,
                    "row": [file.id, file.size, file.md5, file.uploaded_at],
                    "action": "restored",
                    "address": address,
                }
            )
        return file

    def delete_source(
        self, instance_id: str, source_name: str, *, address: str, why: Literal["unrun"] | None = None
    ) -> None:
        """Sets the source's folder aside, names and all, for whoever runs the
        server. The caller deletes the Instance."""
        with self._lock:
            self.finish_operations()
            size = sum(f.size for f in self.live(instance_id))
            with CONNECTION_LOCK, self._conn:
                self._conn.execute(
                    "INSERT OR REPLACE INTO upload_deleted (instance_id, name, size, deleted_at, why) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (instance_id, source_name, size, self.now().isoformat(), why),
                )
                self._log("deleted source", instance_id, source_name, address)
            try:
                self._set_aside(instance_id)
            except OSError:
                self._write("DELETE FROM upload_deleted WHERE instance_id = ?", (instance_id,))
                raise

    def _set_aside(self, instance_id: str) -> None:
        folder = self.folder(instance_id)
        if folder.is_dir():
            target = self.removed_root / "sources" / instance_id
            target.parent.mkdir(parents=True, exist_ok=True)
            _replace(folder, target)
        with CONNECTION_LOCK, self._conn:
            self._conn.execute("DELETE FROM upload_files WHERE instance_id = ? AND removed_at IS NULL", (instance_id,))
            self._conn.execute("DELETE FROM upload_sources WHERE instance_id = ?", (instance_id,))

    def _require_source(self, instance_id: str) -> None:
        if not self.is_upload_source(instance_id):
            raise UploadRefused(self.gone(instance_id) or "This source takes no uploaded files.", status=404)

    # --- one change, safe to repeat ----------------------------------------

    def _begin(self, plan: dict[str, Any]) -> int | None:
        with CONNECTION_LOCK, self._conn:
            return self._conn.execute("INSERT INTO upload_ops (plan) VALUES (?)", (json.dumps(plan),)).lastrowid

    def _run(self, plan: dict[str, Any]) -> None:
        op = self._begin(plan)
        old = None if plan["out_name"] is None else self.folder(plan["instance_id"]) / plan["out_name"]
        had_old = old is not None and old.is_file()
        kept_here = False
        try:
            if plan["out"] is not None:
                kept_here = self._keep_old(plan)
            self._move(plan)
            self._record(op, plan)
        except (OSError, sqlite3.OperationalError) as exc:
            arrived = plan["incoming"] is not None and not Path(plan["incoming"]).exists()
            if arrived or (had_old and old is not None and not old.is_file()):
                # Past undoing: the record stays, for `finish_operations`.
                raise _unfinished(plan["name"], exc) from exc
            # The live file is untouched, so the change didn't happen. The
            # record goes first: while it is there, the kept copy must be.
            self._write("DELETE FROM upload_ops WHERE id = ?", (op,))
            if kept_here:
                self._kept(plan["out"]).unlink(missing_ok=True)
            raise

    def _keep_old(self, plan: dict[str, Any]) -> bool:
        """The file being retired gets its copy in the store before anything
        else happens to it. Returns whether one was made now."""
        kept = self._kept(plan["out"])
        current = self.folder(plan["instance_id"]) / plan["out_name"]
        if kept.exists() or not current.is_file():
            return False
        self.removed_root.mkdir(parents=True, exist_ok=True)
        _keep(current, kept)
        _sync_folder(self.removed_root)
        return True

    def _move(self, plan: dict[str, Any]) -> None:
        folder = self.folder(plan["instance_id"])
        if plan["incoming"] is None:
            (folder / plan["out_name"]).unlink(missing_ok=True)
            if folder.is_dir():
                _sync_folder(folder)
            return
        incoming, target = Path(plan["incoming"]), folder / plan["name"]
        if incoming.exists():
            folder.mkdir(parents=True, exist_ok=True)
            _replace(incoming, target)
            _sync_folder(incoming.parent)
        if plan["out_name"] not in (None, plan["name"]):
            old = folder / plan["out_name"]
            if old.is_file():
                # Where case is ignored the two spellings are one file, the new
                # one, which only needs its spelling.
                if target.is_file() and os.path.samefile(old, target):
                    os.rename(old, target)
                else:
                    old.unlink()
        _sync_folder(folder)

    def _record(self, op: int | None, plan: dict[str, Any]) -> None:
        instance_id, name = plan["instance_id"], plan["name"]
        with CONNECTION_LOCK, self._conn:
            if plan["out"] is not None:
                if self._kept(plan["out"]).is_file():
                    self._conn.execute(
                        "UPDATE upload_files SET removed_at = ?, removed_why = ? WHERE id = ?",
                        (
                            self.now().isoformat(),
                            "removed" if plan["row"] is None else "replaced",
                            plan["out"],
                        ),
                    )
                else:
                    # It was missing, so there is nothing to keep.
                    self._conn.execute("DELETE FROM upload_files WHERE id = ?", (plan["out"],))
            if plan["row"] is not None:
                file_id, size, md5, uploaded_at = plan["row"]
                self._conn.execute(
                    "INSERT INTO upload_files (id, instance_id, name, name_key, size, md5, uploaded_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?) "
                    "ON CONFLICT (id) DO UPDATE SET removed_at = NULL, removed_why = NULL",
                    (file_id, instance_id, name, name_key(name), size, md5, uploaded_at),
                )
                # What failed before was another reading of another file.
                self._conn.execute(
                    "UPDATE doc_states SET error = NULL WHERE instance_id = ? AND label = ?", (instance_id, name)
                )
            self._changed(instance_id)
            self._log(plan["action"], instance_id, name, plan["address"])
            self._conn.execute("DELETE FROM upload_ops WHERE id = ?", (op,))

    def finish_operations(self) -> None:
        """Finishes the changes recorded as begun and not as done."""
        with self._lock:
            for op, raw in self._rows("SELECT id, plan FROM upload_ops ORDER BY id"):
                plan = json.loads(raw)
                if self._never_happened(plan):
                    self._write("DELETE FROM upload_ops WHERE id = ?", (op,))
                    continue
                if plan["out"] is not None:
                    self._keep_old(plan)
                self._move(plan)
                self._record(op, plan)

    def _never_happened(self, plan: dict[str, Any]) -> bool:
        """Its new file is neither waiting nor in place."""
        if plan["incoming"] is None or Path(plan["incoming"]).exists():
            return False
        target = self.folder(plan["instance_id"]) / plan["name"]
        return not target.is_file() or _md5(target) != plan["row"][2]

    # --- startup and time ---------------------------------------------------

    def deleted_ids(self) -> list[str]:
        return [row[0] for row in self._rows("SELECT instance_id FROM upload_deleted")]

    def recover(self) -> None:
        """For a server that is starting: finishes what was begun and drops
        unfinished uploads. A missing file stays missing."""
        with self._lock:
            self.finish_operations()
            for (instance_id,) in self._rows("SELECT instance_id FROM upload_deleted"):
                if self.is_upload_source(instance_id):
                    self._set_aside(instance_id)
            if self.staging.is_dir():
                for path in self.staging.iterdir():
                    path.unlink(missing_ok=True)

    def purge(self) -> None:
        """Deletes for good what has been kept long enough."""
        expired = self._expired_before()
        with self._lock:
            for file in self._files("WHERE removed_at <= ?", (expired,)):
                self._kept(file.id).unlink(missing_ok=True)
                self._write("DELETE FROM upload_files WHERE id = ?", (file.id,))
            for (instance_id,) in self._rows("SELECT instance_id FROM upload_deleted WHERE deleted_at <= ?", (expired,)):
                shutil.rmtree(self.removed_root / "sources" / instance_id, ignore_errors=True)
                self._write("DELETE FROM upload_deleted WHERE instance_id = ?", (instance_id,))
            log_expired = (self.now() - timedelta(days=self.limits.log_days)).isoformat()
            self._write("DELETE FROM upload_log WHERE time <= ?", (log_expired,))

    # --- what a run sees ----------------------------------------------------

    def missing(self, instance_id: str) -> list[UploadedFile]:
        folder = self.folder(instance_id)
        # By the names listed, not `is_file`, which ignores case on some disks:
        # a run would then leave the file out, and remove its document.
        names = {p.name for p in folder.iterdir() if p.is_file()} if folder.is_dir() else set()
        return [f for f in self.live(instance_id) if unicodedata.normalize("NFC", f.name) not in names]

    def _adopt(self, instance_id: str) -> None:
        """Takes in `.docx` files somebody put in the folder by hand, or that
        are newer than a restored database: those directly in it, with a safe
        name no file has."""
        folder = self.folder(instance_id)
        for path in sorted(folder.iterdir()):
            try:
                if path.is_symlink() or not path.is_file() or safe_name(path.name) != path.name:
                    continue
            except UploadRefused:
                continue
            if self.clash(instance_id, path.name) is not None:
                continue
            with CONNECTION_LOCK, self._conn:
                self._conn.execute(
                    "INSERT INTO upload_files (id, instance_id, name, name_key, size, md5, uploaded_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (
                        uuid.uuid4().hex,
                        instance_id,
                        path.name,
                        name_key(path.name),
                        path.stat().st_size,
                        _md5(path),
                        self.now().isoformat(),
                    ),
                )

    def discover(self, instance_id: str, discover: Callable[[], list[SourceDoc]]) -> list[SourceDoc]:
        """A run's listing of an upload source: only its recorded files, with
        none moving meanwhile, and nothing at all if one is missing."""
        with self._lock:
            self.finish_operations()
            if not self.folder(instance_id).is_dir():
                raise SourceNotFoundError(
                    "This source's uploaded files aren't in the server's data folder. Nothing was removed."
                )
            self._adopt(instance_id)
            missing = self.missing(instance_id)
            if missing:
                names = ", ".join(f.name for f in missing[:10])
                more = f" and {len(missing) - 10} more" if len(missing) > 10 else ""
                raise MissingFilesError(
                    f"Uploaded files are missing from the server: {names}{more}. Nothing was removed. "
                    "Upload them again, or remove them from this source."
                )
            names_in_use = {f.name for f in self.live(instance_id)}
            return [doc for doc in discover() if doc.label in names_in_use]


def disk_full(exc: Exception) -> bool:
    if isinstance(exc, sqlite3.OperationalError):
        # SQLite often meets a full disk first.
        return "disk is full" in str(exc)
    return isinstance(exc, OSError) and exc.errno in (errno.ENOSPC, errno.EDQUOT)


def _unfinished(name: str, exc: Exception) -> UploadRefused:
    reason = "The server's disk is full" if disk_full(exc) else "Something went wrong on the server"
    return UploadRefused(
        f"{reason} part way through changing {name}. The change will be finished with the next one, "
        "or when the server is restarted.",
        status=507 if disk_full(exc) else 500,
    )
