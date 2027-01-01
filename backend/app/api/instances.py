"""The Instances API router (spec §8, ADR-0025/0026): a catalog of
source+sink recipes, never a partition of the graph itself.

    POST   /instances          {name?, source_type, source_path, sinks[]} -> {instance_id}
    GET    /instances          -> list, most-recently-run first
    GET    /instances/{id}     -> source_type, source_path, sinks, latest job summary
    PATCH  /instances/{id}     {name?, source_path?} -> rename, or follow a moved folder
    DELETE /instances/{id}     -> catalog-only; underlying graph/vector data untouched.
                                  An upload source's files are kept for a while (#212)
    GET    /instances/{id}/documents ?q=&state=&limit=&offset= -> {documents, total, counts}

`create_instances_router` takes a `JobRunner`, the same seam
`create_jobs_router` uses — `runner.sources`/`runner.sinks` validate an
instance's source_type/sinks at creation time (rather than only when a job
is later run against it), and `runner.instances` (ADR-0025) is the store.
"""

from __future__ import annotations

import asyncio
import unicodedata
import uuid
from collections import Counter
from dataclasses import asdict
from typing import Annotated, Literal

from fastapi import APIRouter, Header, HTTPException, Query, Request
from pydantic import BaseModel

from app.api._models import ResponseModel
from app.api._registry_validation import validate_source_and_sinks
from app.api.uploads import client_address, require_app_header
from app.jobs.runner import JobRunner
from app.jobs.store import (
    DocumentRecord,
    DocumentState,
    DuplicateInstanceError,
    InstanceRow,
    JobStatusValue,
    auto_instance_name,
    now_iso,
)
from app.pipeline.registry import FOLDER_SOURCES
from app.uploads.store import UploadStore

MISSING_FILE = "The file is missing from the server. Upload it again, or remove it."


class CreateInstanceRequest(BaseModel):
    name: str | None = None
    source_type: str
    # Left out for an upload source, whose folder the server makes.
    source_path: str | None = None
    sinks: list[str]
    # Its files are uploaded from the browser (#212). Word documents only.
    uploads: bool | None = None
    # Add source's: an upload source removed if it is never run (#213).
    remove_if_unrun: bool | None = None


class CreateInstanceResponse(ResponseModel):
    instance_id: str


class OutcomeCountsOut(ResponseModel):
    updated: int
    skipped: int
    removed: int
    failed: int


class InstanceOut(ResponseModel):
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
    # Its files are uploaded, and changed here; `source_path` is the server's.
    uploads: bool
    # Null when there is no job, or the last job has no result yet.
    last_job_outcomes: OutcomeCountsOut | None


class InstanceListResponse(ResponseModel):
    instances: list[InstanceOut]


class DocumentOut(ResponseModel):
    # `file:<file_id>` for an uploaded file no run has read.
    doc_id: str
    # The path within the source. None for a row from before it was recorded.
    label: str | None
    # `waiting`: an uploaded file no run has read as it is now.
    state: DocumentState | Literal["waiting"]
    warning: str | None
    error: str | None
    # When its content was last extracted, not when a run last saw it.
    last_read_at: str | None
    # The last reading left something unread that looks like it should have
    # been read (#213). Null where that isn't known, which is not "no".
    unread: bool | None = None
    # Of an upload source: what remove takes.
    file_id: str | None = None


class DocumentCountsOut(ResponseModel):
    all: int
    warning: int
    failed: int
    unread: int


class DocumentListResponse(ResponseModel):
    documents: list[DocumentOut]
    # How many match the search and filter.
    total: int
    # Of the whole source, whatever the search and filter.
    counts: DocumentCountsOut


def _searchable(text: str) -> str:
    """One form for a name and what is typed for it: a macOS file name has its
    accents apart from their letters."""
    return unicodedata.normalize("NFC", text).casefold()


class UpdateInstanceRequest(BaseModel):
    """At least one of the two."""

    name: str | None = None
    # A folder source's new folder (#125).
    source_path: str | None = None


def _document_out(d: DocumentRecord) -> DocumentOut:
    return DocumentOut(
        doc_id=d.doc_id,
        label=d.label,
        state=d.state,
        warning=d.warning,
        error=d.error,
        last_read_at=d.last_read_at,
        unread=d.unread,
    )


def _to_instance_out(row: InstanceRow, uploads: bool) -> InstanceOut:
    return InstanceOut(
        id=row.id,
        name=row.name,
        source_type=row.source_type,
        source_path=row.source_path,
        sinks=row.sinks,
        created_at=row.created_at,
        updated_at=row.updated_at,
        job_count=row.job_count,
        last_status=row.last_status,
        last_run_at=row.last_run_at,
        last_config_id=row.last_config_id,
        uploads=uploads,
        last_job_outcomes=(
            None if row.last_job_outcomes is None else OutcomeCountsOut(**asdict(row.last_job_outcomes))
        ),
    )


def create_instances_router(
    runner: JobRunner,
) -> APIRouter:
    instances = runner.instances

    def uploading(instance_id: str) -> UploadStore | None:
        """The upload store, if this is an upload source."""
        store = runner.uploads
        return store if store is not None and store.is_upload_source(instance_id) else None

    def out(row: InstanceRow) -> InstanceOut:
        return _to_instance_out(row, uploading(row.id) is not None)

    def refuse_upload_folders(source_type: str, source_path: str) -> None:
        """A second source over uploaded files could change them unasked."""
        store = runner.uploads
        if store is None or source_type not in FOLDER_SOURCES:
            return
        if store.overlaps(source_path):
            raise HTTPException(422, "That folder holds uploaded files, which belong to their own source.")

    def removed_or_not_found(instance_id: str) -> HTTPException:
        """For the source's page, which shows what became of one apart from
        an address that never was a source."""
        gone = None if runner.uploads is None else runner.uploads.gone(instance_id)
        return HTTPException(404, {"message": gone, "gone": True} if gone else "Source not found")

    def not_found(instance_id: str) -> HTTPException:
        gone = None if runner.uploads is None else runner.uploads.gone(instance_id)
        return HTTPException(404, gone or "Source not found")

    def unused_name(wanted: str) -> str:
        taken = {row.name for row in instances.list_instances()}
        name, n = wanted, 2
        while name in taken:
            name, n = f"{wanted} ({n})", n + 1
        return name

    def documents_of(instance_id: str) -> list[DocumentOut]:
        records = runner.hashes.documents(instance_id)
        store = uploading(instance_id)
        if store is None:
            return [_document_out(d) for d in records]
        # The files are what there is; a run says what became of each.
        by_label = {d.label: d for d in records}
        gone = {f.id for f in store.missing(instance_id)}
        listed = []
        for file in store.live(instance_id):
            record = by_label.get(file.name)
            document = (
                _document_out(record)
                if record is not None
                else DocumentOut(
                    doc_id=f"file:{file.id}",
                    label=file.name,
                    state="waiting",
                    warning=None,
                    error=None,
                    last_read_at=None,
                )
            )
            document.file_id = file.id
            if file.id in gone:
                document.state, document.error = "failed", MISSING_FILE
            elif document.state != "failed" and (
                record is None or runner.hashes.get_hash(instance_id, record.doc_id) != file.md5
            ):
                document.state = "waiting"
            if document.state in ("failed", "waiting"):
                # What the last reading missed was in another file, or unread.
                document.unread = None
            listed.append(document)
        return listed
    router = APIRouter(prefix="/instances", tags=["instances"])

    @router.post("", response_model=CreateInstanceResponse, status_code=201)
    async def create_instance(
        payload: CreateInstanceRequest, x_knotlore_request: str | None = Header(default=None)
    ) -> CreateInstanceResponse:
        validate_source_and_sinks(runner.sources, runner.sinks, payload.source_type, payload.sinks)
        if payload.remove_if_unrun and not payload.uploads:
            raise HTTPException(422, "Only an upload source can be removed if unrun")
        instance_id = uuid.uuid4().hex
        source_path = payload.source_path
        name = (payload.name or "").strip()
        if payload.uploads:
            require_app_header(x_knotlore_request)
            if runner.uploads is None or payload.source_type != "docx":
                raise HTTPException(422, "Only Word documents can be uploaded")
            if source_path is not None:
                raise HTTPException(422, "An upload source has no source_path to give")
            source_path = str(
                runner.uploads.create_source(instance_id, remove_if_unrun=bool(payload.remove_if_unrun))
            )
            # Here, with no `await` before the insert, so that two people
            # adding one at once get different names (#213).
            name = name or unused_name("Uploaded documents")
        elif source_path is None:
            raise HTTPException(422, "Give a source_path")
        else:
            refuse_upload_folders(payload.source_type, source_path)

        # A blank/whitespace-only name is treated the same as an omitted
        # one — nothing downstream (the Instances page, a rename prompt)
        # wants to display an instance with an empty label.
        name = name or auto_instance_name(payload.source_type, source_path)
        try:
            instances.create_instance(
                instance_id, name, payload.source_type, source_path, payload.sinks, now_iso()
            )
        except DuplicateInstanceError as exc:
            if payload.uploads and runner.uploads is not None:
                runner.uploads.forget_source(instance_id)
            # An object detail, like the Configs API's 422 `{errors}`, so the
            # Ingest page can link to the instance that already exists (#75).
            raise HTTPException(
                409, {"message": str(exc), "existing_instance_id": exc.existing_instance_id}
            ) from exc
        return CreateInstanceResponse(instance_id=instance_id)

    @router.get("", response_model=InstanceListResponse)
    async def list_instances() -> InstanceListResponse:
        return InstanceListResponse(instances=[out(row) for row in instances.list_instances()])

    @router.get("/{instance_id}", response_model=InstanceOut)
    async def get_instance(instance_id: str) -> InstanceOut:
        row = instances.get_instance(instance_id)
        if row is None:
            raise removed_or_not_found(instance_id)
        return out(row)

    @router.get("/{instance_id}/documents", response_model=DocumentListResponse)
    def list_documents(
        instance_id: str,
        q: str = "",
        state: Literal["all", "problems", "unread"] = "all",
        limit: Annotated[int, Query(ge=1, le=100)] = 50,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> DocumentListResponse:
        if not instances.exists(instance_id):
            raise not_found(instance_id)
        documents = documents_of(instance_id)
        states = Counter(d.state for d in documents)
        wanted = _searchable(q.strip())
        matches = [
            d
            for d in documents
            if wanted in _searchable(d.label or d.doc_id)
            and (state == "all" or (d.unread is True if state == "unread" else d.state != "read"))
        ]
        matches.sort(key=lambda d: (d.label is None, _searchable(d.label or d.doc_id), d.doc_id))
        return DocumentListResponse(
            documents=matches[offset : offset + limit],
            total=len(matches),
            counts=DocumentCountsOut(
                all=len(documents),
                warning=states["warning"],
                failed=states["failed"],
                unread=sum(d.unread is True for d in documents),
            ),
        )

    @router.patch("/{instance_id}", response_model=InstanceOut)
    async def update_instance(instance_id: str, payload: UpdateInstanceRequest) -> InstanceOut:
        current = instances.get_instance(instance_id)
        if current is None:
            raise HTTPException(404, "Source not found")
        if payload.name is None and payload.source_path is None:
            raise HTTPException(422, "Give a name, a source_path or both")
        source_path = payload.source_path
        if source_path is not None and source_path != current.source_path:
            if uploading(instance_id) is not None:
                raise HTTPException(422, "This source's files are uploaded, so it has no folder to change")
            if current.source_type not in FOLDER_SOURCES:
                raise HTTPException(422, f"The path of a {current.source_type!r} source can't be changed")
            if not source_path.strip():
                raise HTTPException(422, "source_path can't be blank")
            refuse_upload_folders(current.source_type, source_path)
            # No await from here to the write, so no job can start in between.
            if runner.is_busy(instance_id):
                raise HTTPException(409, "A job is running for this source")
        try:
            instances.update_instance(instance_id, now_iso(), name=payload.name, source_path=source_path)
        except DuplicateInstanceError as exc:
            raise HTTPException(
                409, {"message": str(exc), "existing_instance_id": exc.existing_instance_id}
            ) from exc
        row = instances.get_instance(instance_id)
        assert row is not None  # can't vanish between the write and this read
        return out(row)

    @router.delete("/{instance_id}", status_code=204)
    async def delete_instance(
        instance_id: str, request: Request, x_knotlore_request: str | None = Header(default=None)
    ) -> None:
        row = instances.get_instance(instance_id)
        if row is None:
            raise not_found(instance_id)
        store = uploading(instance_id)
        if store is not None:
            require_app_header(x_knotlore_request)
            if runner.is_busy(instance_id):
                raise HTTPException(409, "A job is running for this source")
            try:
                await asyncio.to_thread(store.delete_source, instance_id, row.name, address=client_address(request))
            except OSError as exc:
                raise HTTPException(500, f"The source's files couldn't be set aside: {exc.strerror}.") from exc
        instances.delete_instance(instance_id)

    return router
