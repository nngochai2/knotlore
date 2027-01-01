"""Uploading, removing and restoring the files of an upload source (#212).

    GET    /uploads/limits
    GET    /instances/{id}/uploads                       rules, what is unread, what happened
    PUT    /instances/{id}/files?name=&replace=          the body is the file
    DELETE /instances/{id}/files/{file_id}
    GET    /instances/{id}/files/removed
    POST   /instances/{id}/files/{file_id}/restore?replace=

There is no login (ADR-0032). Requests that change something need the
`X-Knotlore-Request` header: another website can't send it without a preflight,
which nothing here answers.

The file is the body itself, not a multipart form, so its size is checked as it
is read: a form is taken in whole before a handler sees it.
"""

from __future__ import annotations

import asyncio
import os
import sqlite3
import time
from collections.abc import Callable
from functools import partial
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from starlette.requests import ClientDisconnect

from app.api._models import ResponseModel
from app.jobs.store import InstanceRow
from app.uploads.checks import check_word_file
from app.uploads.errors import UploadRefused
from app.uploads.names import name_key, safe_name
from app.uploads.service import Rules, UploadService
from app.uploads.store import MB, disk_full


def client_address(request: Request) -> str:
    """For the log. Behind a proxy it may be the proxy's."""
    return request.client.host if request.client else "unknown"


def require_app_header(x_knotlore_request: str | None = Header(default=None)) -> None:
    if not x_knotlore_request:
        raise HTTPException(403, "Send the X-Knotlore-Request header with requests that change files.")


class UploadLimitsOut(ResponseModel):
    max_file_bytes: int
    max_files: int
    max_total_bytes: int
    keep_days: int


class UploadedFileOut(ResponseModel):
    file_id: str
    name: str
    replaced: bool
    # Why no run will read it by itself, if none will.
    rules: Rules


class RemovedFileOut(ResponseModel):
    file_id: str
    name: str
    why: Literal["removed", "replaced"]
    removed_at: str
    expires_at: str
    # Its requirements haven't left the graph yet.
    still_in_graph: bool
    # A restore would replace a file in use.
    name_in_use: bool


class RemovedFilesResponse(ResponseModel):
    files: list[RemovedFileOut]


class UploadLogOut(ResponseModel):
    time: str
    action: str
    name: str


class UploadStateOut(ResponseModel):
    rules: Rules
    # The next run will read documents again, not only the new ones.
    rules_changed: bool
    # There are changes a run will start for by itself. Not after a failed one.
    unread: bool
    # The files in the source, so the page can ask about a clash before sending.
    names: list[str]
    log: list[UploadLogOut]
    # When the source is removed if it isn't run and nothing more is done with
    # it (#213). Null for one that stays.
    removes_at: str | None


def create_uploads_router(service: UploadService) -> APIRouter:
    router = APIRouter(tags=["uploads"])
    store, runner, limits = service.store, service.runner, service.store.limits
    changing = [Depends(require_app_header)]

    def source(instance_id: str) -> InstanceRow:
        instance = runner.instances.get_instance(instance_id)
        if instance is None:
            raise HTTPException(404, store.gone(instance_id) or "Source not found")
        if not store.is_upload_source(instance_id):
            raise HTTPException(422, "This source reads a folder on the server; its files aren't changed here.")
        return instance

    @router.get("/uploads/limits", response_model=UploadLimitsOut)
    def upload_limits() -> UploadLimitsOut:
        return UploadLimitsOut(
            max_file_bytes=limits.max_file,
            max_files=limits.max_files,
            max_total_bytes=limits.max_total,
            keep_days=limits.keep_days,
        )

    @router.get("/instances/{instance_id}/uploads", response_model=UploadStateOut)
    def upload_state(instance_id: str) -> UploadStateOut:
        instance = source(instance_id)
        return UploadStateOut(
            rules=service.rules(instance)[0],
            rules_changed=service.rules_changed(instance),
            unread=service.due(instance_id),
            names=[f.name for f in store.present(instance_id)],
            log=[UploadLogOut(time=e.time, action=e.action, name=e.name) for e in store.log(instance_id)],
            removes_at=store.removes_at(instance_id),
        )

    async def receive(request: Request, name: str, path: Path) -> None:
        """Writes the body to `path`, stopping as soon as it is too big."""
        stream = request.stream().__aiter__()
        before = await asyncio.to_thread(store.total_bytes)
        size = 0
        deadline = time.monotonic() + service.timing.longest
        try:
            with path.open("xb") as file:
                while True:
                    try:
                        left = max(deadline - time.monotonic(), 0)
                        chunk = await asyncio.wait_for(anext(stream), min(service.timing.idle, left))
                    except StopAsyncIteration:
                        break
                    except TimeoutError:
                        raise UploadRefused(f"{name} stopped arriving, or took too long. Try again.", status=408) from None
                    size += len(chunk)
                    service.arriving_bytes += len(chunk)
                    if size > limits.max_file:
                        raise UploadRefused(
                            f"{name} is more than {limits.max_file // MB} MB. "
                            "Whoever runs the server can raise KNOTLORE_UPLOAD_MAX_FILE_MB.",
                            status=413,
                        )
                    if before + service.arriving_bytes > limits.max_total:
                        raise store.full()
                    file.write(chunk)
                file.flush()
                await asyncio.to_thread(os.fsync, file.fileno())
        finally:
            service.arriving_bytes -= size

    @router.put(
        "/instances/{instance_id}/files",
        response_model=UploadedFileOut,
        status_code=201,
        dependencies=changing,
        openapi_extra={
            "requestBody": {
                "required": True,
                "content": {"application/octet-stream": {"schema": {"type": "string", "format": "binary"}}},
            }
        },
    )
    async def upload_file(
        instance_id: str, name: str, request: Request, replace: bool = False
    ) -> UploadedFileOut:
        instance = source(instance_id)
        try:
            safe = safe_name(name)
            current = await asyncio.to_thread(store.in_use, instance_id, safe)
            if current is not None and not replace:
                raise UploadRefused(f"{current.name} is already in this source.", status=409)
            if sum(service.arriving.values()) >= limits.max_in_flight:
                raise UploadRefused("The server is taking in other uploads. Try again in a moment.", status=503)
            staged = store.new_staging_path()
            service.arriving[instance_id] += 1
            try:
                await receive(request, safe, staged)
                await asyncio.to_thread(
                    check_word_file, staged, safe, max_unpacked=limits.max_unpacked, max_xml=limits.max_xml
                )
                file, replaced = await asyncio.to_thread(
                    store.add, instance_id, staged, safe, replace=replace, address=client_address(request)
                )
            finally:
                service.arriving[instance_id] -= 1
                service.arrived(instance_id)
                staged.unlink(missing_ok=True)
        except UploadRefused as exc:
            raise HTTPException(exc.status, str(exc)) from exc
        except ClientDisconnect as exc:
            # Nobody is there to read this.
            raise HTTPException(400, f"{name} didn't finish uploading.") from exc
        except OSError as exc:
            if disk_full(exc):
                raise HTTPException(507, f"The server's disk is full. {safe} wasn't saved.") from exc
            raise HTTPException(500, f"{safe} couldn't be saved: {exc.strerror}. Try again.") from exc
        except sqlite3.OperationalError as exc:
            if not disk_full(exc):
                raise
            raise HTTPException(507, f"The server's disk is full. {safe} wasn't saved.") from exc
        service.schedule(instance_id)
        return UploadedFileOut(file_id=file.id, name=file.name, replaced=replaced, rules=service.rules(instance)[0])

    async def change(instance_id: str, action: Callable[[], object]) -> None:
        try:
            await asyncio.to_thread(action)
        except UploadRefused as exc:
            raise HTTPException(exc.status, str(exc)) from exc
        except OSError as exc:
            if disk_full(exc):
                raise HTTPException(507, "The server's disk is full. Nothing was changed.") from exc
            raise HTTPException(500, f"The file couldn't be changed: {exc.strerror}. Try again.") from exc
        except sqlite3.OperationalError as exc:
            if not disk_full(exc):
                raise
            raise HTTPException(507, "The server's disk is full. Nothing was changed.") from exc
        service.schedule(instance_id)

    @router.delete("/instances/{instance_id}/files/{file_id}", status_code=204, dependencies=changing)
    async def remove_file(instance_id: str, file_id: str, request: Request) -> None:
        source(instance_id)
        await change(instance_id, partial(store.remove, instance_id, file_id, address=client_address(request)))

    @router.get("/instances/{instance_id}/files/removed", response_model=RemovedFilesResponse)
    def removed_files(instance_id: str) -> RemovedFilesResponse:
        source(instance_id)
        live = {name_key(f.name) for f in store.live(instance_id)}
        present = {name_key(f.name) for f in store.present(instance_id)}
        recorded = {d.label for d in runner.hashes.documents(instance_id) if d.last_read_at is not None}
        return RemovedFilesResponse(
            files=[
                RemovedFileOut(
                    file_id=f.id,
                    name=f.name,
                    why="replaced" if f.removed_why == "replaced" else "removed",
                    removed_at=f.removed_at or "",
                    expires_at=store.expires_at(f.removed_at or ""),
                    still_in_graph=name_key(f.name) not in live and f.name in recorded,
                    name_in_use=name_key(f.name) in present,
                )
                for f in store.removed(instance_id)
            ]
        )

    @router.post("/instances/{instance_id}/files/{file_id}/restore", status_code=204, dependencies=changing)
    async def restore_file(instance_id: str, file_id: str, request: Request, replace: bool = False) -> None:
        source(instance_id)
        await change(
            instance_id,
            partial(store.restore, instance_id, file_id, replace=replace, address=client_address(request)),
        )

    return router
