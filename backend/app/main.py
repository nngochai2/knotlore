"""Knotlore's FastAPI app (spec §4.2, §8).

    uvicorn app.main:create_app --factory

`create_app` opens the single shared SQLite operational store (spec §3)
each `JobRunner` job writes into, wires the Jobs API router over it, and
returns the app. It's a factory rather than a bare module-level `app` on
purpose: a module-level `app = create_app()` would open (and create, if
missing) the default on-disk `knotlore.sqlite3` as a side effect of merely
*importing* this module — including from `tests/test_api_jobs.py`, which
needs `create_app` to point at a throwaway `:memory:`/`tmp_path` database
instead. `ConfigsStore` has the same on-call-not-on-import shape: it
`mkdir`s `configs_dir` if missing, so `tests/test_api_configs.py` points it
at a throwaway `tmp_path` for the same reason.
"""

from __future__ import annotations

import asyncio
import logging
import os
import threading
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse

from app.api.configs import create_config_templates_router, create_configs_router
from app.api.graph import OVERVIEW_CAP, create_graph_router
from app.api.instances import create_instances_router
from app.api.jobs import create_jobs_router
from app.api.plugins import create_plugins_router
from app.api.correct import create_correct_router
from app.api.preview import create_preview_router
from app.pipeline.sources.docx import Parsed
from app.pipeline.sources.kept import KeptReadings
from app.api.runtime import create_runtime_router
from app.api.suggest import create_suggest_router
from app.api.uploads import create_uploads_router
from app.configs.store import ConfigsStore
from app.db.graph_schema import upgrade_at_startup
from app.db.graph_store import GraphStore, Neo4jGraphStore
from app.jobs.runner import JobRunner
from app.jobs.store import CorrectionStore, HashStore, connect, now_iso
from app.plugins.catalog import PluginCatalog
from app.plugins.credentials import CredentialStore
from app.plugins.health import Prober
from app.plugins.manifest import REPO_ROOT, discover_manifests
from app.plugins.store import PluginStore
from app.plugins.supervisor import HealthProber, Launcher, SubprocessLauncher, Supervisor
from app.pipeline.registry import SINKS, SOURCES
from app.pipeline.sinks.base import SinkAdapter
from app.pipeline.suggest.types import Limits
from app.runtime import docker_runtime
from app.uploads.service import Timing, UploadService
from app.uploads.store import MB, UploadLimits, UploadStore
from app.sample import DEFAULT_SAMPLE_ROOT
from app.sample import seed_sample as seed_sample_project

logger = logging.getLogger(__name__)

API_PREFIX = "/api"

INTERRUPTED_JOB_ERROR = "The server stopped during this job. Run it again to continue."

DEFAULT_DB_PATH = os.environ.get("KNOTLORE_DB_PATH", "./knotlore.sqlite3")
DEFAULT_CONFIGS_DIR = os.environ.get("KNOTLORE_CONFIGS_DIR", "./configs")
DEFAULT_FIXTURES_DIR = os.environ.get("KNOTLORE_FIXTURES_DIR", "./tests/fixtures")


def plugin_dirs_from_env(env: Mapping[str, str]) -> list[Path]:
    """`KNOTLORE_PLUGIN_DIRS` (os.pathsep-separated; empty means none), or
    the repo's own `knowledge-mcp/` and `plugins/` (ADR-0039)."""
    raw = env.get("KNOTLORE_PLUGIN_DIRS")
    if raw is None:
        return [REPO_ROOT / "knowledge-mcp", REPO_ROOT / "plugins"]
    return [Path(p) for p in raw.split(os.pathsep) if p.strip()]


def overview_cap_from_env(env: Mapping[str, str]) -> int:
    """`KNOTLORE_GRAPH_OVERVIEW_NODES`: how many nodes the Graph page's
    overview draws at most (#142), 500 by default."""
    raw = env.get("KNOTLORE_GRAPH_OVERVIEW_NODES") or str(OVERVIEW_CAP)
    try:
        cap = int(raw)
    except ValueError:
        cap = 0
    if cap < 1:
        raise ValueError(f"KNOTLORE_GRAPH_OVERVIEW_NODES must be a whole number above 0, not {raw!r}")
    return cap


def _positive(env: Mapping[str, str], name: str, default: float, parse: Callable[[str], float]) -> float:
    raw = env.get(name) or str(default)
    try:
        value = parse(raw)
    except ValueError:
        value = 0
    if not value > 0:
        raise ValueError(f"{name} must be a number above 0, not {raw!r}")
    return value


def suggest_limits_from_env(env: Mapping[str, str]) -> Limits:
    """How much of a folder "Suggest rules" reads (#153): at most
    `KNOTLORE_SUGGEST_MAX_NOTES` notes (2000), `KNOTLORE_SUGGEST_MAX_DOCX`
    Word files (50), for about `KNOTLORE_SUGGEST_SECONDS` seconds (10)."""
    default = Limits()
    return Limits(
        max_notes=int(_positive(env, "KNOTLORE_SUGGEST_MAX_NOTES", default.max_notes, int)),
        max_docx=int(_positive(env, "KNOTLORE_SUGGEST_MAX_DOCX", default.max_docx, int)),
        seconds=_positive(env, "KNOTLORE_SUGGEST_SECONDS", default.seconds, float),
    )


def preview_cache_bytes_from_env(env: Mapping[str, str]) -> int:
    """`KNOTLORE_PREVIEW_CACHE_MB` (150): the most memory what previews read
    from Word documents may take while it is kept for the next one (#222)."""
    return int(_positive(env, "KNOTLORE_PREVIEW_CACHE_MB", 150, int)) * 1_000_000


def upload_limits_from_env(env: Mapping[str, str]) -> UploadLimits:
    """The limits on uploaded files (#212): `KNOTLORE_UPLOAD_MAX_FILE_MB` (25),
    `KNOTLORE_UPLOAD_MAX_FILES` per upload (200), `KNOTLORE_UPLOAD_MAX_TOTAL_MB`
    (2000), `KNOTLORE_UPLOAD_MAX_UNPACKED_MB` (200), `KNOTLORE_UPLOAD_MAX_XML_MB`
    (50), `KNOTLORE_UPLOAD_MAX_IN_FLIGHT` (8), `KNOTLORE_UPLOAD_KEEP_DAYS` (30),
    `KNOTLORE_UPLOAD_UNRUN_DAYS` (30) and `KNOTLORE_UPLOAD_LOG_DAYS` (90)."""
    default = UploadLimits()

    def whole(name: str, value: int) -> int:
        return int(_positive(env, f"KNOTLORE_UPLOAD_{name}", value, int))

    return UploadLimits(
        max_file=whole("MAX_FILE_MB", default.max_file // MB) * MB,
        max_files=whole("MAX_FILES", default.max_files),
        max_total=whole("MAX_TOTAL_MB", default.max_total // MB) * MB,
        max_unpacked=whole("MAX_UNPACKED_MB", default.max_unpacked // MB) * MB,
        max_xml=whole("MAX_XML_MB", default.max_xml // MB) * MB,
        max_in_flight=whole("MAX_IN_FLIGHT", default.max_in_flight),
        keep_days=whole("KEEP_DAYS", default.keep_days),
        unrun_days=whole("UNRUN_DAYS", default.unrun_days),
        log_days=whole("LOG_DAYS", default.log_days),
    )


# How long shutdown waits for the startup graph upgrade.
UPGRADE_SHUTDOWN_SECONDS = 30


def create_app(
    db_path: str = DEFAULT_DB_PATH,
    configs_dir: str = DEFAULT_CONFIGS_DIR,
    fixtures_dir: str = DEFAULT_FIXTURES_DIR,
    sources: dict[str, tuple[type, Callable[[str], Any]]] = SOURCES,
    sinks: dict[str, Callable[[], SinkAdapter]] = SINKS,
    plugin_dirs: list[Path] | None = None,
    data_dir: str | None = None,
    launcher: Launcher | None = None,
    prober: HealthProber | None = None,
    env: Mapping[str, str] | None = None,
    static_dir: str | None = None,
    seed_sample: bool | None = None,
    sample_dir: str | None = None,
    graph_store: GraphStore | None = None,
    upload_timing: Timing = Timing(),
    upload_clock: Callable[[], datetime] | None = None,
) -> FastAPI:
    """`sources`/`sinks` default to the real registries but are injectable —
    the same seam `cli.run_ingest` and `JobRunner` leave at their defaults —
    so API-level tests can exercise a full job run with a recording fake
    sink instead of a live Neo4j.

    The plugin pieces (ADR-0039) are injectable the same way: tests pass a
    fake `launcher` and `prober` so nothing is spawned or probed. Local
    plugins that are enabled start with the app and stop with it.

    The API is mounted under `/api` (ADR-0040). `static_dir`
    (`KNOTLORE_STATIC_DIR`) serves the built frontend from `/`. `seed_sample`
    (`KNOTLORE_SEED_SAMPLE=1`) seeds the sample project from `sample_dir`
    (`KNOTLORE_SAMPLE_DIR`) on a first start with no Instances."""
    env = os.environ if env is None else env
    overview_cap = overview_cap_from_env(env)
    suggest_limits = suggest_limits_from_env(env)
    static_dir = static_dir if static_dir is not None else env.get("KNOTLORE_STATIC_DIR") or None
    if seed_sample is None:
        seed_sample = env.get("KNOTLORE_SEED_SAMPLE") == "1"
    sample_root = Path(sample_dir or env.get("KNOTLORE_SAMPLE_DIR") or DEFAULT_SAMPLE_ROOT)
    conn = connect(db_path)
    docker = docker_runtime(env)
    data_root = Path(data_dir or env.get("KNOTLORE_DATA_DIR") or "./data")
    upload_store = UploadStore(conn, data_root, upload_limits_from_env(env))
    if upload_clock is not None:
        upload_store.now = upload_clock
    runner = JobRunner(conn, sources=sources, sinks=sinks, docker=docker, uploads=upload_store)
    configs_store = ConfigsStore(configs_dir)
    uploads = UploadService(upload_store, runner, configs_store, upload_timing)

    manifests, manifest_errors = discover_manifests(
        plugin_dirs_from_env(env) if plugin_dirs is None else plugin_dirs
    )
    for error in manifest_errors:
        logger.warning("plugin manifest rejected: %s", error)
    plugin_store = PluginStore(conn)
    catalog = PluginCatalog(manifests, manifest_errors, plugin_store, env)
    credentials = CredentialStore(data_root / "plugins")
    prober = prober or Prober()
    supervisor = Supervisor(
        launcher=launcher or SubprocessLauncher(),
        prober=prober,
        credentials=credentials,
        store=plugin_store,
        bind=env.get("KNOTLORE_BIND") or "127.0.0.1",
        base_env=env,
    )

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        # Before anything starts a job: rows a stopped server left unfinished
        # would otherwise show as running for good (#127).
        runner.store.fail_unfinished_jobs(INTERRUPTED_JOB_ERROR, now_iso())
        # Off the event loop: a large graph takes a while, and the app doesn't
        # wait for it to start serving (ADR-0050).
        upgrade = None
        if graph_store is None:
            upgrade = threading.Thread(target=upgrade_at_startup, daemon=True)
            upgrade.start()
        await uploads.start()
        supervisor.autostart(catalog.managed_manifests())
        if seed_sample:
            await seed_sample_project(runner, configs_store, sample_root)
        try:
            yield
        finally:
            uploads.stop()
            supervisor.shutdown()
            # So the driver isn't closed under it. One that outlasts the wait
            # is left: the next start or run carries on.
            if upgrade is not None:
                await asyncio.to_thread(upgrade.join, UPGRADE_SHUTDOWN_SECONDS)

    app = FastAPI(title="Knotlore", lifespan=lifespan)

    @app.get(f"{API_PREFIX}/health", tags=["health"])
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    app.include_router(create_runtime_router(docker), prefix=API_PREFIX)
    app.include_router(create_jobs_router(runner, configs_store), prefix=API_PREFIX)
    app.include_router(create_instances_router(runner), prefix=API_PREFIX)
    # For tests, which ask for what is otherwise done hourly.
    app.state.uploads = uploads
    app.include_router(create_uploads_router(uploads), prefix=API_PREFIX)
    app.include_router(create_configs_router(configs_store), prefix=API_PREFIX)
    app.include_router(create_config_templates_router(), prefix=API_PREFIX)
    app.include_router(
        create_suggest_router(
            suggest_limits, docker=docker, hide=upload_store.hide_paths, used=upload_store.touch_path
        ),
        prefix=API_PREFIX,
    )
    # What previews read from Word documents, kept for the next one (#222).
    kept: KeptReadings[Parsed] = KeptReadings(preview_cache_bytes_from_env(env))
    app.include_router(
        create_correct_router(
            docker=docker, hide=upload_store.hide_paths, kept=kept, used=upload_store.touch_path
        ),
        prefix=API_PREFIX,
    )
    app.include_router(
        create_preview_router(
            configs_store,
            fixtures_dir=fixtures_dir,
            sources=sources,
            docker=docker,
            hide=upload_store.hide_paths,
            used=upload_store.touch_path,
            kept=kept,
        ),
        prefix=API_PREFIX,
    )
    app.include_router(create_plugins_router(catalog, supervisor, credentials, prober), prefix=API_PREFIX)
    app.include_router(
        create_graph_router(
            graph_store or Neo4jGraphStore(), CorrectionStore(conn), HashStore(conn), overview_cap=overview_cap
        ),
        prefix=API_PREFIX,
    )
    if static_dir:
        _serve_frontend(app, Path(static_dir))
    return app


def _serve_frontend(app: FastAPI, static_dir: Path) -> None:
    """Serve the built frontend (ADR-0033, ADR-0040). A path that names a
    file inside `static_dir` gets that file; any other non-API path gets
    `index.html`, so react-router's client-side routes survive a reload.
    Registered after every API route, so it never shadows one."""
    root = static_dir.resolve()
    index = root / "index.html"
    if not index.is_file():
        raise RuntimeError(f"KNOTLORE_STATIC_DIR has no index.html: {root}")
    api = API_PREFIX.strip("/")

    @app.api_route("/{full_path:path}", methods=["GET", "HEAD"], include_in_schema=False)
    async def frontend(full_path: str) -> FileResponse:
        if full_path == api or full_path.startswith(f"{api}/"):
            raise HTTPException(404, "Not Found")
        candidate = (root / full_path).resolve()
        if full_path and candidate.is_relative_to(root) and candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(index)
