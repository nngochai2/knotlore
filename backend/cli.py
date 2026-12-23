"""Phase 1 entry point (spec §4.2): run the pipeline without API or UI.

    python cli.py ingest --source obsidian --path ./fixtures/vault \\
        --sink neo4j --config default.yml --db ./knotlore.sqlite3

    python cli.py ingest --source docx --path ./fixtures/docs \\
        --sink neo4j --config br_requirements.yml --db ./knotlore.sqlite3

`--db` is optional: omitting it runs a one-shot full ingest with no
hash-skip, no doc-removal cleanup, and no SQLite side effects (the same
shape a `preview` run wants — see `Pipeline.run`'s docstring). Passing it
enables incremental re-ingestion (spec §6.1-§6.3) against that SQLite file,
recorded under the Instance for this source, path and sinks (ADR-0025). The
file is created if missing; `:memory:` also works, though it's only useful for
in-process callers since the CLI process doesn't outlive the command).
"""

from __future__ import annotations

import argparse
import sys
from typing import Any, Callable

from app.jobs.store import CorrectionStore, HashStore, InstanceStore, SourceKeyStore, connect, now_iso
from app.pipeline.core import Pipeline
from app.pipeline.registry import EXTRACTION_VERSION, SINKS, SOURCES
from app.pipeline.sinks.base import SinkAdapter
from app.pipeline.source_keys import GraphLookupError
from app.pipeline.sources.base import SourceAdapter, SourceUnavailableError


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="cli.py")
    subparsers = parser.add_subparsers(dest="command", required=True)

    ingest = subparsers.add_parser("ingest", help="Run the pipeline once against a source")
    ingest.add_argument("--source", required=True, choices=sorted(SOURCES))
    ingest.add_argument("--path", required=True, help="Path to the vault/document folder")
    ingest.add_argument("--sink", required=True, nargs="+", choices=sorted(SINKS))
    ingest.add_argument("--config", required=True, help="Path to the source's YAML config")
    ingest.add_argument(
        "--db",
        default=None,
        help=(
            "Path to the SQLite operational store (spec §6.1). Enables "
            "incremental re-ingestion: unchanged docs are skipped, changed "
            "docs are cleaned up before rewriting, and docs removed from "
            "the source are cleaned up too. Omit for a one-shot full ingest."
        ),
    )

    return parser.parse_args(argv)


def run_ingest(
    args: argparse.Namespace,
    sources: dict[str, tuple[type, Callable[[str], Any]]] = SOURCES,
    sinks: dict[str, Callable[[], SinkAdapter]] = SINKS,
) -> int:
    adapter_cls, config_loader = sources[args.source]
    config = config_loader(args.config)
    source: SourceAdapter = adapter_cls(config)
    active_sinks = [sinks[name]() for name in args.sink]

    conn = connect(args.db) if args.db else None
    store = HashStore(conn) if conn else None
    # The same Instance the UI would use for this source and these sinks.
    instance_id = (
        InstanceStore(conn).get_or_create_instance(args.source, args.path, args.sink, now_iso())
        if conn
        else None
    )

    def progress(doc_id: str, fraction: float) -> None:
        print(f"[{fraction:5.0%}] {doc_id}")

    try:
        result = Pipeline().run(
            source=source,
            source_path=args.path,
            sinks=active_sinks,
            config=config,
            progress=progress,
            store=store,
            extraction_version=EXTRACTION_VERSION[args.source](config),
            tombstones=CorrectionStore(conn).tombstoned_edges if conn else None,
            instance_id=instance_id,
            keys=SourceKeyStore(conn) if conn else None,
        )
    except (SourceUnavailableError, GraphLookupError) as exc:
        print(exc, file=sys.stderr)
        return 1

    failed = [s for s in result.doc_statuses if s.outcome == "failed"]
    updated = sum(1 for s in result.doc_statuses if s.outcome == "updated")
    skipped = sum(1 for s in result.doc_statuses if s.outcome == "skipped")
    removed = sum(1 for s in result.doc_statuses if s.outcome == "removed")
    print(
        f"Done: {updated} updated, {skipped} skipped, {removed} removed, "
        f"{len(failed)} failed, {len(result.doc_statuses)} total"
    )
    for status in failed:
        print(f"  FAILED {status.doc_id}: {status.error}")
    for orphan in result.orphans:
        print(f"  ORPHANED {orphan.edge_id}: {orphan.reason}")

    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.command == "ingest":
        return run_ingest(args)
    return 1


if __name__ == "__main__":
    sys.exit(main())
