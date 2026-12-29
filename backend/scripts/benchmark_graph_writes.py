"""How long writing a document to Neo4j takes as the graph grows (#191).

Seeds a synthetic graph of a given number of commits directly, shaped as the
sink writes it, then times a batch of documents through the real `Pipeline`
and `Neo4jSink`: new ones (a first run) and seeded ones (read again). Each
document is one commit linking three files.

It DELETES EVERYTHING in the database. Point it at a throwaway Neo4j:

    cd backend
    NEO4J_TEST_URI=bolt://127.0.0.1:17687 PYTHONPATH=.. \\
        uv run --locked python scripts/benchmark_graph_writes.py

`--profile` also prints each distinct sink query's time and db hits at the
largest size. `--full N ...` instead times whole runs of N documents from an
empty graph, first and read again.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib
import os
import tempfile
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

from app.db.neo4j_client import get_driver
from app.jobs.store import HashStore, connect
from app.pipeline.core import Pipeline
from app.pipeline.sinks.neo4j import Neo4jSink
from app.pipeline.types import Entity, ExtractionResult, LoadedDoc, Relationship, SourceDoc

_kg_schema = importlib.import_module("kg-schema")

FILES_PER_COMMIT = 3


def _sha(text: str) -> str:
    return hashlib.sha1(text.encode()).hexdigest()


def _files(index: int) -> list[tuple[str, str]]:
    """(id, path) of the files commit `index` changes. There is one file per
    two commits, so files are shared."""
    paths = [f"src/module{n % 97}/file{n}.py" for n in (index // 2, index // 2 + 1, index // 2 + 2)]
    return [(_sha(f"file:{path}"), path) for path in paths]


class SyntheticCommits:
    source_type = "synthetic"

    def __init__(self, indexes: range) -> None:
        self._indexes = {_sha(f"commit:{i}"): i for i in indexes}

    def discover(self, source_path: str) -> list[SourceDoc]:
        return [SourceDoc(doc_id, "", _sha(f"content:{i}")) for doc_id, i in self._indexes.items()]

    def load(self, doc: SourceDoc) -> LoadedDoc:
        return LoadedDoc(doc, "")

    def extract(self, loaded: LoadedDoc, config: Any) -> ExtractionResult:
        doc = loaded.doc
        index = self._indexes[doc.doc_id]
        files = _files(index)
        commit = Entity(doc.doc_id, "COMMIT", f"Commit {index}", "explicit", properties={"native_id": str(index)})
        return ExtractionResult(
            doc_id=doc.doc_id,
            content_hash=doc.content_hash,
            entities=(commit, *(Entity(i, "SOURCE_FILE", p, "explicit", properties={"path": p}) for i, p in files)),
            relationships=tuple(
                Relationship(doc.doc_id, i, "CHANGES", "explicit", properties={"via": f"commit {index}"})
                for i, _ in files
            ),
        )


def seed(session: Any, commits: int) -> None:
    """Writes commits 0..commits-1 in bulk, without the shared node label: the
    first sink to run upgrades the graph, as it would one from before ADR-0050."""
    session.run("MATCH (n) CALL (n) { DETACH DELETE n } IN TRANSACTIONS OF 10000 ROWS").consume()
    for row in session.run("SHOW CONSTRAINTS YIELD name").data():
        session.run(f"DROP CONSTRAINT {row['name']}").consume()
    for row in session.run("SHOW INDEXES YIELD name, type WHERE type <> 'LOOKUP' RETURN name").data():
        session.run(f"DROP INDEX {row['name']}").consume()
    # Unindexed CREATE, then MATCH by a temporary index so seeding stays quick.
    session.run("CREATE INDEX bench_seed FOR (n:BENCH_SEED) ON (n.id)").consume()
    session.run("CALL db.awaitIndexes()").consume()
    version = _kg_schema.SCHEMA_VERSION
    files = {i: p for c in range(commits) for i, p in _files(c)}
    rows = [{"id": i, "path": p} for i, p in files.items()]
    for start in range(0, len(rows), 5000):
        session.run(
            f"UNWIND $rows AS row CREATE (n:SOURCE_FILE:BENCH_SEED) SET n.id = row.id, n.name = row.path, "
            "n.path = row.path, n.origin = 'explicit', n.schema_version = $v",
            rows=rows[start : start + 5000],
            v=version,
        ).consume()
    batch = []
    for c in range(commits):
        batch.append(
            {"id": _sha(f"commit:{c}"), "hash": _sha(f"content:{c}"), "n": str(c), "files": [i for i, _ in _files(c)]}
        )
        if len(batch) == 2000 or c == commits - 1:
            session.run(
                f"UNWIND $rows AS row CREATE (n:COMMIT) SET n.id = row.id, n.name = 'Commit ' + row.n, "
                "n.native_id = row.n, n.origin = 'explicit', n.source_doc = row.id, n.content_hash = row.hash, "
                "n.schema_version = $v WITH n, row UNWIND row.files AS f MATCH (file:BENCH_SEED {id: f}) "
                "CREATE (n)-[r:CHANGES {origin: 'explicit', source_doc: row.id, content_hash: row.hash, "
                "schema_version: $v, via: 'commit ' + row.n}]->(file)",
                rows=batch,
                v=version,
            ).consume()
            batch = []
    session.run("DROP INDEX bench_seed").consume()
    session.run("MATCH (n:BENCH_SEED) CALL (n) { REMOVE n:BENCH_SEED } IN TRANSACTIONS OF 10000 ROWS").consume()


class _Recorder:
    """A driver that runs each of the sink's queries with PROFILE."""

    def __init__(self) -> None:
        self.totals: dict[str, list[float]] = defaultdict(lambda: [0, 0.0, 0])

    def session(self) -> Any:
        return _RecordingSession(get_driver().session(), self.totals)


class _Rows(list[Any]):
    def consume(self) -> None:
        pass

    def single(self) -> Any:
        return self[0] if self else None


class _RecordingSession:
    def __init__(self, session: Any, totals: dict[str, list[float]]) -> None:
        self._session = session
        self._totals = totals

    def __enter__(self) -> _RecordingSession:
        return self

    def __exit__(self, *exc: Any) -> None:
        self._session.close()

    def run(self, query: str, **params: Any) -> Any:
        # The upgrade's own statements can't all be profiled.
        if query.startswith(("CREATE INDEX", "CALL db.", "SHOW")) or "IN TRANSACTIONS" in query:
            return self._session.run(query, **params)
        started = time.perf_counter()
        result = self._session.run("PROFILE " + query, **params)
        rows = _Rows(result)
        profile = result.consume().profile
        total = self._totals[query]
        total[0] += 1
        total[1] += time.perf_counter() - started
        total[2] += _db_hits(profile)
        return rows


def _db_hits(plan: Any) -> int:
    return int(plan.get("dbHits", 0)) + sum(_db_hits(child) for child in plan.get("children", []))


def timed(sink: Any, indexes: range, db: Path) -> float:
    """Milliseconds per document for one `Pipeline.run` over these commits."""
    conn = connect(str(db))
    started = time.perf_counter()
    result = Pipeline().run(
        SyntheticCommits(indexes), "", [sink], {}, lambda d, f: None, store=HashStore(conn), instance_id="bench"
    )
    elapsed = time.perf_counter() - started
    conn.execute("DELETE FROM doc_hashes")
    conn.commit()
    conn.close()
    failed = [s for s in result.doc_statuses if s.outcome != "updated"]
    assert not failed, failed[:1]
    return elapsed * 1000 / len(indexes)


def full_runs(sizes: list[int], db_dir: Path) -> None:
    print("| Commits | First run, s | Read again, s |\n|---|---|---|")
    for size in sizes:
        with get_driver().session() as session:
            seed(session, 0)
        db = db_dir / f"full-{size}.db"
        first = timed(Neo4jSink(), range(size), db) * size / 1000
        again = timed(Neo4jSink(), range(size), db) * size / 1000
        print(f"| {size:,} | {first:.0f} | {again:.0f} |", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sizes", type=int, nargs="+", default=[1000, 4000, 16000], help="commits seeded")
    parser.add_argument("--docs", type=int, default=50, help="documents timed at each size")
    parser.add_argument("--profile", action="store_true")
    parser.add_argument("--full", type=int, nargs="+", help="time whole runs of this many documents instead")
    args = parser.parse_args()

    os.environ["NEO4J_URI"] = os.environ["NEO4J_TEST_URI"]
    os.environ["NEO4J_USER"] = os.environ.get("NEO4J_TEST_USER", "neo4j")
    os.environ["NEO4J_PASSWORD"] = os.environ.get("NEO4J_TEST_PASSWORD", "password")

    if args.full:
        with tempfile.TemporaryDirectory() as tmp:
            full_runs(args.full, Path(tmp))
        return

    print("| Commits | Nodes | First run, ms/doc | Read again, ms/doc |\n|---|---|---|---|")
    profiles = []
    with tempfile.TemporaryDirectory() as tmp:
        for size in args.sizes:
            with get_driver().session() as session:
                seed(session, size)
                nodes = session.run("MATCH (n) RETURN count(n) AS c").single()["c"]
            db = Path(tmp) / f"{size}.db"
            timed(Neo4jSink(), range(size + 10_000, size + 10_010), db)  # warm the plan cache
            first = timed(Neo4jSink(), range(size, size + args.docs), db)
            again = timed(Neo4jSink(), range(0, args.docs), db)
            print(f"| {size:,} | {nodes:,} | {first:.1f} | {again:.1f} |", flush=True)
            if args.profile and size == args.sizes[-1]:
                recorder = _Recorder()
                timed(Neo4jSink(recorder), range(size // 2, size // 2 + 20), db)
                profiles.append((size, recorder.totals))

    for size, totals in profiles:
        print(f"\nQueries reading 20 documents again at {size:,} commits:")
        print("| ms/doc | db hits/doc | query |\n|---|---|---|")
        for query, (_, seconds, hits) in sorted(totals.items(), key=lambda kv: -kv[1][1]):
            print(f"| {seconds * 50:.2f} | {hits // 20:,} | `{' '.join(query.split())[:110]}` |")


if __name__ == "__main__":
    main()
