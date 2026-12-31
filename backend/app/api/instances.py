"""The Instances API router (spec §8, ADR-0025/0026): a catalog of
source+sink recipes, never a partition of the graph itself.

    POST   /instances          {name?, source_type, source_path, sinks[]} -> {instance_id}
    GET    /instances          -> list, most-recently-run first
    GET    /instances/{id}     -> source_type, source_path, sinks, latest job summary
    PATCH  /instances/{id}     {name?, source_path?} -> rename, or follow a moved folder
    DELETE /instances/{id}     -> catalog-only; underlying graph/vector data untouched
    GET    /instances/{id}/documents ?q=&state=&limit=&offset= -> {documents, total, counts}

`create_instances_router` takes a `JobRunner`, the same seam
`create_jobs_router` uses — `runner.sources`/`runner.sinks` validate an
instance's source_type/sinks at creation time (rather than only when a job
is later run against it), and `runner.instances` (ADR-0025) is the store.
"""

from __future__ import annotations

import unicodedata
import uuid
from collections import Counter
from dataclasses import asdict
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from app.api._models import ResponseModel
from app.api._registry_validation import validate_source_and_sinks
from app.jobs.runner import JobRunner
from app.jobs.store import (
    DocumentState,
    DuplicateInstanceError,
    InstanceRow,
    JobStatusValue,
    auto_instance_name,
    now_iso,
)
from app.pipeline.registry import FOLDER_SOURCES


class CreateInstanceRequest(BaseModel):
    name: str | None = None
    source_type: str
    source_path: str
    sinks: list[str]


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
    # Null when there is no job, or the last job has no result yet.
    last_job_outcomes: OutcomeCountsOut | None


class InstanceListResponse(ResponseModel):
    instances: list[InstanceOut]


class DocumentOut(ResponseModel):
    doc_id: str
    # The path within the source. None for a row from before it was recorded.
    label: str | None
    state: DocumentState
    warning: str | None
    error: str | None
    # When its content was last extracted, not when a run last saw it.
    last_read_at: str | None


class DocumentCountsOut(ResponseModel):
    all: int
    warning: int
    failed: int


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


def _to_instance_out(row: InstanceRow) -> InstanceOut:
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
        last_job_outcomes=(
            None if row.last_job_outcomes is None else OutcomeCountsOut(**asdict(row.last_job_outcomes))
        ),
    )


def create_instances_router(
    runner: JobRunner,
) -> APIRouter:
    instances = runner.instances
    router = APIRouter(prefix="/instances", tags=["instances"])

    @router.post("", response_model=CreateInstanceResponse, status_code=201)
    async def create_instance(payload: CreateInstanceRequest) -> CreateInstanceResponse:
        validate_source_and_sinks(runner.sources, runner.sinks, payload.source_type, payload.sinks)

        # A blank/whitespace-only name is treated the same as an omitted
        # one — nothing downstream (the Instances page, a rename prompt)
        # wants to display an instance with an empty label.
        name = (payload.name or "").strip() or auto_instance_name(payload.source_type, payload.source_path)
        instance_id = uuid.uuid4().hex
        try:
            instances.create_instance(
                instance_id, name, payload.source_type, payload.source_path, payload.sinks, now_iso()
            )
        except DuplicateInstanceError as exc:
            # An object detail, like the Configs API's 422 `{errors}`, so the
            # Ingest page can link to the instance that already exists (#75).
            raise HTTPException(
                409, {"message": str(exc), "existing_instance_id": exc.existing_instance_id}
            ) from exc
        return CreateInstanceResponse(instance_id=instance_id)

    @router.get("", response_model=InstanceListResponse)
    async def list_instances() -> InstanceListResponse:
        return InstanceListResponse(instances=[_to_instance_out(row) for row in instances.list_instances()])

    @router.get("/{instance_id}", response_model=InstanceOut)
    async def get_instance(instance_id: str) -> InstanceOut:
        row = instances.get_instance(instance_id)
        if row is None:
            raise HTTPException(404, "Source not found")
        return _to_instance_out(row)

    @router.get("/{instance_id}/documents", response_model=DocumentListResponse)
    def list_documents(
        instance_id: str,
        q: str = "",
        state: Literal["all", "problems"] = "all",
        limit: Annotated[int, Query(ge=1, le=100)] = 50,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> DocumentListResponse:
        if instances.get_instance(instance_id) is None:
            raise HTTPException(404, "Source not found")
        documents = runner.hashes.documents(instance_id)
        states = Counter(d.state for d in documents)
        wanted = _searchable(q.strip())
        matches = [
            d
            for d in documents
            if wanted in _searchable(d.label or d.doc_id) and (state == "all" or d.state != "read")
        ]
        matches.sort(key=lambda d: (d.label is None, _searchable(d.label or d.doc_id), d.doc_id))
        return DocumentListResponse(
            documents=[
                DocumentOut(
                    doc_id=d.doc_id,
                    label=d.label,
                    state=d.state,
                    warning=d.warning,
                    error=d.error,
                    last_read_at=d.last_read_at,
                )
                for d in matches[offset : offset + limit]
            ],
            total=len(matches),
            counts=DocumentCountsOut(all=len(documents), warning=states["warning"], failed=states["failed"]),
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
            if current.source_type not in FOLDER_SOURCES:
                raise HTTPException(422, f"The path of a {current.source_type!r} source can't be changed")
            if not source_path.strip():
                raise HTTPException(422, "source_path can't be blank")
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
        return _to_instance_out(row)

    @router.delete("/{instance_id}", status_code=204)
    async def delete_instance(instance_id: str) -> None:
        if instances.get_instance(instance_id) is None:
            raise HTTPException(404, "Source not found")
        instances.delete_instance(instance_id)

    return router
