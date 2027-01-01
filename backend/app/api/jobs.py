"""The Jobs API router (spec §8): the FastAPI surface over `JobRunner`.

    POST   /jobs              {instance_id, config_id, allow_empty_source?} -> {job_id}
    GET    /jobs               -> paginated job history; ?instance_id= filters to one instance
    GET    /jobs/{id}          -> status, progress %, per-doc results
    POST   /jobs/{id}/cancel

Polling only — no SSE (spec §9: it has caused problems in the team's
corporate proxy environment).

`POST /jobs` takes `{instance_id, config_id}` (ADR-0025) rather than raw
source/sink fields — `source_type`/`source_path`/`sinks` are resolved from
the instance here, then forwarded to `JobRunner.start`, so `JobRunner`
itself stays about run mechanics rather than instance bookkeeping.
`config_id` is a `ConfigsStore` id (a file stem, as the UI lists them):
it's resolved to its file here, and an unknown id is a 404.

`create_jobs_router` takes a `JobRunner` rather than reaching for global
state, so tests can wire a fake source/sink registry through it exactly
like `cli.run_ingest` does — `runner.instances` (ADR-0025) is the same
seam.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from app.api._models import ResponseModel
from app.api._registry_validation import validate_source_and_sinks
from app.configs.store import ConfigsStore, InvalidConfigIdError
from app.jobs.runner import JobRunner
from app.jobs.store import JobErrorCode, JobRow, JobStatusValue
from app.pipeline.types import DocOutcome


class CreateJobRequest(BaseModel):
    instance_id: str
    config_id: str
    # Run even if the source has no documents, removing every one the
    # Instance recorded (#139). Without it such a run fails, removing nothing.
    allow_empty_source: bool = False


class CreateJobResponse(ResponseModel):
    job_id: str


class DocStatusOut(ResponseModel):
    doc_id: str
    outcome: DocOutcome
    error: str | None = None
    warning: str | None = None
    label: str | None = None
    # As on a document of the source (#213). Null for jobs from before it.
    unread: bool | None = None


class OrphanFlagOut(ResponseModel):
    edge_id: str
    reason: str


class JobOut(ResponseModel):
    id: str
    instance_id: str
    source_type: str
    source_path: str
    sinks: list[str]
    config_id: str
    status: JobStatusValue
    progress: float
    doc_statuses: list[DocStatusOut]
    orphans: list[OrphanFlagOut]
    # About the run as a whole. A document's own warning is on its status.
    warnings: list[str]
    error: str | None
    # Set for the failures the UI offers a way on from (#139).
    error_code: JobErrorCode | None
    created_at: str
    updated_at: str


class JobListResponse(ResponseModel):
    jobs: list[JobOut]
    total: int
    limit: int
    offset: int


def _to_job_out(row: JobRow) -> JobOut:
    doc_statuses = row.result.doc_statuses if row.result is not None else []
    orphans = row.result.orphans if row.result is not None else []
    warnings = row.result.warnings if row.result is not None else []
    return JobOut(
        id=row.id,
        instance_id=row.instance_id,
        source_type=row.source_type,
        source_path=row.source_path,
        sinks=row.sinks,
        config_id=row.config_id,
        status=row.status,
        progress=row.progress,
        doc_statuses=[
            DocStatusOut(
                doc_id=s.doc_id,
                outcome=s.outcome,
                error=s.error,
                warning=s.warning,
                label=s.label,
                unread=s.unread,
            )
            for s in doc_statuses
        ],
        orphans=[OrphanFlagOut(edge_id=o.edge_id, reason=o.reason) for o in orphans],
        warnings=warnings,
        error=row.error,
        error_code=row.error_code,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def create_jobs_router(runner: JobRunner, configs: ConfigsStore) -> APIRouter:
    router = APIRouter(prefix="/jobs", tags=["jobs"])

    @router.post("", response_model=CreateJobResponse, status_code=201)
    async def create_job(payload: CreateJobRequest) -> CreateJobResponse:
        instance = runner.instances.get_instance(payload.instance_id)
        if instance is None:
            gone = None if runner.uploads is None else runner.uploads.gone(payload.instance_id)
            raise HTTPException(404, gone or f"Source not found: {payload.instance_id!r}")
        validate_source_and_sinks(runner.sources, runner.sinks, instance.source_type, instance.sinks)
        not_found = HTTPException(404, f"Config not found: {payload.config_id!r}")
        try:
            config_path = configs.path_for(payload.config_id)
        except InvalidConfigIdError as exc:
            raise not_found from exc
        if config_path is None:
            raise not_found

        # Two runs at once would each read files the other is about (#212).
        if runner.uploads is not None and runner.uploads.is_upload_source(instance.id):
            if runner.is_busy(instance.id):
                raise HTTPException(409, "A job is already running for this source")

        job_id = await runner.start(
            instance_id=instance.id,
            source_type=instance.source_type,
            source_path=instance.source_path,
            sink_types=instance.sinks,
            config_id=payload.config_id,
            config_path=str(config_path),
            allow_empty_source=payload.allow_empty_source,
        )
        return CreateJobResponse(job_id=job_id)

    @router.get("", response_model=JobListResponse)
    async def list_jobs(
        limit: int = Query(default=20, ge=1, le=100),
        offset: int = Query(default=0, ge=0),
        instance_id: str | None = Query(default=None),
    ) -> JobListResponse:
        rows, total = runner.store.list_jobs(limit=limit, offset=offset, instance_id=instance_id)
        return JobListResponse(
            jobs=[_to_job_out(row) for row in rows], total=total, limit=limit, offset=offset
        )

    @router.get("/{job_id}", response_model=JobOut)
    async def get_job(job_id: str) -> JobOut:
        row = runner.store.get_job(job_id)
        if row is None:
            raise HTTPException(404, "Job not found")
        return _to_job_out(row)

    @router.post("/{job_id}/cancel", response_model=JobOut)
    async def cancel_job(job_id: str) -> JobOut:
        row = runner.store.get_job(job_id)
        if row is None:
            raise HTTPException(404, "Job not found")
        if row.status not in ("pending", "running"):
            raise HTTPException(409, f"Job is already {row.status}")

        runner.cancel(job_id)
        updated = runner.store.get_job(job_id)
        assert updated is not None  # the row we just read can't vanish under us
        return _to_job_out(updated)

    return router
