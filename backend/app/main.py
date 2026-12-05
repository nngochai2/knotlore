"""Loom's FastAPI app (spec §4.2, §8).

    uvicorn app.main:create_app --factory

`create_app` opens the single shared SQLite operational store (spec §3)
each `JobRunner` job writes into, wires the Jobs API router over it, and
returns the app. It's a factory rather than a bare module-level `app` on
purpose: a module-level `app = create_app()` would open (and create, if
missing) the default on-disk `loom.sqlite3` as a side effect of merely
*importing* this module — including from `tests/test_api_jobs.py`, which
needs `create_app` to point at a throwaway `:memory:`/`tmp_path` database
instead. `ConfigsStore` has the same on-call-not-on-import shape: it
`mkdir`s `configs_dir` if missing, so `tests/test_api_configs.py` points it
at a throwaway `tmp_path` for the same reason.
"""

from __future__ import annotations

import logging
import os
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Callable

from fastapi import FastAPI

from app.api.configs import create_configs_router
from app.api.instances import create_instances_router
from app.api.jobs import create_jobs_router
from app.api.plugins import create_plugins_router
from app.api.preview import create_preview_router
from app.configs.store import ConfigsStore
from app.jobs.runner import JobRunner
from app.jobs.store import connect
from app.plugins.catalog import PluginCatalog
from app.plugins.credentials import CredentialStore
from app.plugins.health import Prober
from app.plugins.manifest import REPO_ROOT, discover_manifests
from app.plugins.store import PluginStore
from app.plugins.supervisor import HealthProber, Launcher, SubprocessLauncher, Supervisor
from app.pipeline.registry import SINKS, SOURCES
from app.pipeline.sinks.base import SinkAdapter

logger = logging.getLogger(__name__)

DEFAULT_DB_PATH = os.environ.get("LOOM_DB_PATH", "./loom.sqlite3")
DEFAULT_CONFIGS_DIR = os.environ.get("LOOM_CONFIGS_DIR", "./configs")
DEFAULT_FIXTURES_DIR = os.environ.get("LOOM_FIXTURES_DIR", "./tests/fixtures")


def plugin_dirs_from_env(env: Mapping[str, str]) -> list[Path]:
    """`KNOTLORE_PLUGIN_DIRS` (os.pathsep-separated; empty means none), or
    the repo's own `knowledge-mcp/` and `plugins/` (ADR-0039)."""
    raw = env.get("KNOTLORE_PLUGIN_DIRS")
    if raw is None:
        return [REPO_ROOT / "knowledge-mcp", REPO_ROOT / "plugins"]
    return [Path(p) for p in raw.split(os.pathsep) if p.strip()]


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
) -> FastAPI:
    """`sources`/`sinks` default to the real registries but are injectable —
    the same seam `cli.run_ingest` and `JobRunner` leave at their defaults —
    so API-level tests can exercise a full job run with a recording fake
    sink instead of a live Neo4j.

    The plugin pieces (ADR-0039) are injectable the same way: tests pass a
    fake `launcher` and `prober` so nothing is spawned or probed. Local
    plugins that are enabled start with the app and stop with it."""
    env = os.environ if env is None else env
    conn = connect(db_path)
    runner = JobRunner(conn, sources=sources, sinks=sinks)
    configs_store = ConfigsStore(configs_dir)

    manifests, manifest_errors = discover_manifests(
        plugin_dirs_from_env(env) if plugin_dirs is None else plugin_dirs
    )
    for error in manifest_errors:
        logger.warning("plugin manifest rejected: %s", error)
    plugin_store = PluginStore(conn)
    catalog = PluginCatalog(manifests, manifest_errors, plugin_store, env)
    credentials = CredentialStore(Path(data_dir or env.get("KNOTLORE_DATA_DIR") or "./data") / "plugins")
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
        supervisor.autostart(catalog.managed_manifests())
        try:
            yield
        finally:
            supervisor.shutdown()

    app = FastAPI(title="Loom", lifespan=lifespan)
    app.include_router(create_jobs_router(runner))
    app.include_router(create_instances_router(runner))
    app.include_router(create_configs_router(configs_store))
    app.include_router(create_preview_router(configs_store, fixtures_dir=fixtures_dir, sources=sources))
    app.include_router(create_plugins_router(catalog, supervisor, credentials, prober))
    return app
