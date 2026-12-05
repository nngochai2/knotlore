"""The sample project (ADR-0040): the synthetic data the quickstart seeds on
first start, defined once.

`SAMPLE_SOURCES` lists what makes up the sample. The seed hook here and
`tests/test_seed_graph.py` both read it, so the sample the quickstart shows
is, by construction, the one the knowledge MCP's seed graph is built from.

Paths are relative to a sample root: `backend/tests/fixtures` in the repo,
`/app/sample` in the backend image (`KNOTLORE_SAMPLE_DIR`).
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from pathlib import Path

import yaml

from app.configs.store import ConfigsStore
from app.jobs.runner import JobRunner
from app.jobs.store import now_iso
from app.pipeline.sources.azure_devops.adapter import fixture_source_path

logger = logging.getLogger(__name__)

DEFAULT_SAMPLE_ROOT = Path(__file__).resolve().parents[1] / "tests" / "fixtures"

# Every seeded Instance writes to the one shared graph.
SAMPLE_SINKS = ["neo4j"]


@dataclass(frozen=True)
class SampleSource:
    name: str  # the seeded Instance's name
    source_type: str
    path: str  # relative to the sample root
    config_file: str  # relative to the sample root
    config_id: str  # the id the config gets in the configs store

    def source_path(self, root: Path) -> str:
        path = root / self.path
        return fixture_source_path(path) if self.source_type == "azure_devops" else str(path)

    def config_path(self, root: Path) -> Path:
        return root / self.config_file


# Spec first, then the vault, then the tracker: the order the seed-graph
# test ingests them in. Each run is independent; the order only keeps logs
# readable.
SAMPLE_SOURCES: tuple[SampleSource, ...] = (
    SampleSource("Sample spec", "docx", "sample_specs", "br_requirements.yml", "sample-spec"),
    SampleSource("Sample vault", "obsidian", "vault", "obsidian_config.yml", "sample-vault"),
    SampleSource(
        "Sample Azure DevOps", "azure_devops", "azure_devops", "azure_devops_config.yml", "sample-azure-devops"
    ),
)


async def seed_sample(runner: JobRunner, configs: ConfigsStore, root: Path) -> list[str]:
    """Seed the sample when the Instance catalog is empty; otherwise do
    nothing. Returns the started job ids.

    Each config is copied into the configs store under its own id (unless a
    config with that id is already there), so a seeded Instance re-runs from
    the UI like any other. Every config is copied before any Instance is
    created: a broken sample (a missing or invalid config) leaves the catalog
    empty, so the next start tries again, rather than half-seeded for good.
    A failed seed is logged, not raised, so it never keeps the backend down."""
    if runner.instances.list_instances():
        return []

    try:
        config_paths = {source.config_id: _copy_config(source, configs, root) for source in SAMPLE_SOURCES}
    except Exception:
        logger.exception("couldn't seed the sample project from %s", root)
        return []

    job_ids: list[str] = []
    for source in SAMPLE_SOURCES:
        config_path = config_paths[source.config_id]
        instance_id = uuid.uuid4().hex
        source_path = source.source_path(root)
        runner.instances.create_instance(
            instance_id, source.name, source.source_type, source_path, SAMPLE_SINKS, now_iso()
        )
        job_ids.append(
            await runner.start(
                instance_id=instance_id,
                source_type=source.source_type,
                source_path=source_path,
                sink_types=SAMPLE_SINKS,
                config_id=source.config_id,
                config_path=str(config_path),
            )
        )
    logger.info("seeded the sample project: %d instances", len(job_ids))
    return job_ids


def _copy_config(source: SampleSource, configs: ConfigsStore, root: Path) -> Path:
    existing = configs.path_for(source.config_id)
    if existing is not None:
        return existing
    data = yaml.safe_load(source.config_path(root).read_text(encoding="utf-8"))
    configs.create_config(source.config_id, source.source_type, data)
    path = configs.path_for(source.config_id)
    if path is None:
        raise RuntimeError(f"config {source.config_id!r} wasn't written")
    return path
