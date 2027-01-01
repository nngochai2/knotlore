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
import functools
import os
import sys
from pathlib import Path
from typing import Any, Callable

from app.db.neo4j_client import UNAVAILABLE_ERRORS, graph_address
from app.jobs.store import (
    CorrectionStore,
    HashStore,
    InstanceStore,
    SourceKeyStore,
    SplitPlan,
    connect,
    now_iso,
)
from app.pipeline.core import Pipeline
from app.pipeline.registry import EXTRACTION_VERSION, SINKS, SOURCES
from app.pipeline.sinks.base import GRAPH_SINKS, GraphUpgradeError, SinkAdapter
from app.pipeline.sinks.neo4j import Neo4jSink
from app.pipeline.source_keys import GraphLookupError, SplitPendingError
from app.pipeline.sources.base import EmptySourceError, SourceAdapter, SourceUnavailableError
from app.pipeline.sources.ids import canonical_path
from app.split_ids import SplitError, apply_split, collisions, preview_split
from app.uploads.store import UploadStore


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="cli.py")
    subparsers = parser.add_subparsers(dest="command", required=True)

    ingest = subparsers.add_parser("ingest", help="Run the pipeline once against a source")
    ingest.add_argument("--source", required=True, choices=sorted(SOURCES))
    ingest.add_argument("--path", required=True, help="Path to the vault or document folder, or the Git repository")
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
    ingest.add_argument(
        "--allow-empty-source",
        action="store_true",
        help=(
            "With --db, remove every recorded document when the source has "
            "none. Without it such a run fails and removes nothing (#139)."
        ),
    )

    split = subparsers.add_parser(
        "split-ids",
        help="Give one of two folders that share documents ids of its own (ADR-0044)",
        description=(
            "Without --instance, lists the Instances whose documents another folder also has. "
            "With it, shows what moving that Instance would change; --apply does it. "
            "Stop the server first."
        ),
    )
    split.add_argument("--db", required=True, help="The server's SQLite operational store")
    split.add_argument("--instance", help="The id of the Instance that gets ids of its own")
    split.add_argument("--apply", action="store_true", help="Make the changes")
    split.add_argument(
        "--own-without-nodes",
        action="store_true",
        help="The folder's own documents have nothing in the graph, as Word files with no requirements",
    )

    return parser.parse_args(argv)


def _print_run_again(instances: InstanceStore, plan: SplitPlan) -> None:
    # Also any Instance of the moving folder created while a split was unfinished.
    moving = canonical_path(plan.source_path)
    instance_ids = plan.reingest + [
        i.id
        for i in instances.list_instances()
        if i.id not in plan.reingest
        and i.source_type == plan.source_type
        and canonical_path(i.source_path) == moving
        and GRAPH_SINKS.intersection(i.sinks)
    ]
    print("Run each of these Instances again:")
    for instance_id in instance_ids:
        instance = instances.get_instance(instance_id)
        if instance is None:
            print(f"  {instance_id}  (deleted since)")
        else:
            print(f"  {instance_id}  {instance.name} ({instance.source_path})")


def run_split_ids(args: argparse.Namespace) -> int:
    # `connect` would create a missing file, and report nothing to split in it.
    if not Path(args.db).is_file():
        print(f"No database at {args.db!r}", file=sys.stderr)
        return 1
    conn = connect(args.db)
    try:
        return _split_ids(args, SourceKeyStore(conn), InstanceStore(conn), Neo4jSink())
    except (SplitError, GraphUpgradeError) as exc:
        print(exc, file=sys.stderr)
    except UNAVAILABLE_ERRORS as exc:
        print(f"Couldn't reach the graph at {graph_address()}: {exc}", file=sys.stderr)
    return 1


def _split_ids(
    args: argparse.Namespace, keys: SourceKeyStore, instances: InstanceStore, graph: Neo4jSink
) -> int:
    pending = keys.pending_split()

    if args.apply and keys.has_running_job():
        print(
            "A job is recorded as running. Stop the server first; if it is already stopped, "
            "start and stop it once to clear the job.",
            file=sys.stderr,
        )
        return 1

    if pending is not None:
        if not args.apply:
            print(f"A split is unfinished, for: {', '.join(pending.instance_ids)}. Run with --apply to finish it.")
            return 0
        if args.instance is not None and args.instance not in pending.instance_ids:
            print("Finish the unfinished split first: run with --apply and no --instance.", file=sys.stderr)
            return 1
        apply_split(keys, graph, pending)
        print("Finished the split.")
        _print_run_again(instances, pending)
        return 0

    if args.instance is None:
        found = collisions(keys)
        if not found:
            print("No documents are shared between folders.")
            return 0
        print("Instances whose documents another folder also has:")
        for c in found:
            print(f"  {c.instance_id}  {c.name} ({c.source_path}): {c.shared} shared")
        print("To see what moving one would change, add --instance <id>.")
        return 0

    if graph_address() is None:
        raise SplitError("NEO4J_URI is not set: name the graph this database's runs wrote to.")
    preview = preview_split(
        keys, graph, args.instance, own_without_nodes=args.own_without_nodes
    )
    plan = preview.plan
    print(f"Graph: {graph_address()}")
    print(f"{plan.source_path} gets ids of its own:")
    print(f"  {len(plan.renamed_docs)} documents renamed in place, with their curated edges and deletions")
    print(
        f"  {len(plan.shared_docs)} shared: they stay with {', '.join(preview.keeping)}, "
        "and this folder gets new copies on its next run"
    )
    if preview.without_nodes:
        count = preview.without_nodes
        print(f"  {count} of its documents {'has' if count == 1 else 'have'} no node in the graph")
    if preview.curated_on_shared:
        print("  Curated edges on shared nodes, which can't be attributed and stay where they are:")
        for edge in preview.curated_on_shared:
            print(f"    {edge}")
    print("  Every document of both sides is written again on the next run.")
    if not args.apply:
        print("Nothing has been changed. Stop the server and add --apply to do it.")
        return 0
    apply_split(keys, graph, plan)
    print("Done.")
    _print_run_again(instances, plan)
    return 0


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
    # A source whose files were uploaded is checked against their records, as
    # the server checks it (#212).
    uploads = UploadStore(conn, os.environ.get("KNOTLORE_DATA_DIR") or "./data") if conn else None
    uploaded = None
    if uploads is not None:
        given = os.path.realpath(args.path)
        uploaded = next(
            (i for i in uploads.source_ids() if os.path.realpath(uploads.folder(i)) == given), None
        )
        # Before an Instance is made: a second one over uploaded files would
        # read them unchecked.
        if uploaded is None and uploads.overlaps(args.path):
            print(
                "That folder holds uploaded files. Give one source's own folder, and set "
                "KNOTLORE_DATA_DIR to the data folder that holds it.",
                file=sys.stderr,
            )
            return 1
    # The same Instance the UI would use for this source and these sinks.
    instance_id = (
        InstanceStore(conn).get_or_create_instance(args.source, args.path, args.sink, now_iso())
        if conn
        else None
    )

    def progress(doc_id: str, fraction: float) -> None:
        print(f"[{fraction:5.0%}] {doc_id}")

    guard = None
    allow_empty_source = args.allow_empty_source
    if conn is not None and uploads is not None and instance_id is not None and uploads.is_upload_source(instance_id):
        if instance_id != uploaded:
            print("Set KNOTLORE_DATA_DIR to the data folder that holds this source's uploads.", file=sys.stderr)
            return 1
        guard = functools.partial(uploads.discover, instance_id)
        allow_empty_source = True
        uploads.keep_source(instance_id)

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
            allow_empty_source=allow_empty_source,
            discover_guard=guard,
        )
    except EmptySourceError as exc:
        print(f"{exc} With cli.py: add --allow-empty-source.", file=sys.stderr)
        return 1
    except (SourceUnavailableError, GraphLookupError, SplitPendingError, GraphUpgradeError) as exc:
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
    for warning in result.warnings:
        print(f"  WARNING {warning}")
    for status in failed:
        print(f"  FAILED {status.doc_id}: {status.error}")
    for orphan in result.orphans:
        print(f"  ORPHANED {orphan.edge_id}: {orphan.reason}")

    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.command == "ingest":
        return run_ingest(args)
    if args.command == "split-ids":
        return run_split_ids(args)
    return 1


if __name__ == "__main__":
    sys.exit(main())
