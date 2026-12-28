# WORK IN PROGRESS: #191 stage 1 measurements and prototypes

Not product code, and not for merging. Neo4j 5.26.35 community in Docker, 4 CPUs,
15 GiB, synthetic data only (one commit linking three files per document, one
file per two commits).

## Run it

It DELETES EVERYTHING in the database. From `backend/`:

    docker run -d --name knotlore-test-neo4j -p 127.0.0.1:17687:7687 -e NEO4J_AUTH=neo4j/password neo4j:5-community
    export NEO4J_TEST_URI=bolt://127.0.0.1:17687
    export PYTHONPATH=..:.:scripts:scripts/bench_191_wip
    uv run --locked --extra dev python scripts/benchmark_graph_writes.py --profile
    uv run --locked --extra dev python scripts/benchmark_graph_writes.py --variant scripts/bench_191_wip/shared.py
    # reads, upgrade time and a hot file (also needs NEO4J_URI, NEO4J_USER, NEO4J_PASSWORD)
    uv run --locked --extra dev python scripts/bench_191_wip/reads_upgrade.py 16000
    uv run --locked --extra dev python -u scripts/bench_191_wip/full.py

The files here ran from another folder and were not rerun after being copied.

## Write time, ms per document (first run / read again), 50 documents per size

| Variant | 1,000 commits (1,502 nodes) | 4,000 (6,002) | 16,000 (24,002) |
|---|---|---|---|
| today | 59.7 / 63.4 | 134.9 / 144.5 | 455.5 / 451.8 |
| shared label and indexes, queries otherwise unchanged | 34.4 / 36.5 | 60.9 / 67.3 | 149.6 / 149.5 |
| shared label, indexes, two scanning queries rewritten | 21.0 / 23.1 | 22.3 / 21.7 | 21.7 / 22.1 |
| per-label indexes, UNION over all labels | 22.1 / 22.5 | 25.3 / 24.7 | 24.4 / 21.9 |

## Full 2,000-commit run from an empty graph

Today: first run 280 s, read again 338 s. The shared-label run was stopped before
it finished, so there is NO number for it.

## PROFILE, today's sink, db hits per document read again

| Query | 1,000 | 4,000 | 16,000 |
|---|---|---|---|
| relationship MERGE of both endpoints by bare id | 20,106 | 74,106 | 290,106 |
| curated-orphan clearing (`MATCH (a)-[cr]->(b)`) | 16,667 | 61,667 | 241,667 |
| shared-node candidates (`MATCH (n:SOURCE_FILE)-[r]-(m)`) | 11,112 | 41,112 | 161,112 |
| entity MERGE (COMMIT) | 10,071 | 37,071 | 145,071 |
| relationship delete by `source_doc` | 6,666 | 24,666 | 96,666 |

Each of the other node lookups by `source_doc` grows the same way, to about
48,000 to 64,000 at 16,000 commits. With the rewrites, every query is under 100.

## Upgrade of an existing graph (label in batches of 10,000, then build indexes)

| Nodes / relationships | Label | Indexes | "Anything left to label?" check |
|---|---|---|---|
| 24,002 / 48,000 | 0.2 s | 0.4 s | 4 ms |
| 300,002 / 600,000 | 1.2 s | 2.2 s | 38 ms |

## Reads, ms (median of 9): today -> shared label

| Query | 24,002 nodes | 300,002 nodes |
|---|---|---|
| node by id | 11.7 -> 1.2 | 130.1 -> 1.8 |
| MCP edges of a node | 18.0 -> 1.9 | 189.7 -> 1.8 |
| MCP changers of a file | 7.8 -> 1.1 | 71.6 -> 2.0 |
| Graph page, 200 nodes by id | 21.6 -> 6.0 | 200.0 -> 7.3 |
| Graph page, edges among 200 | 18.6 -> 2.7 | 197.4 -> 3.3 |
| find an edge | 11.6 -> 1.7 | 137.6 -> 1.4 |
| Graph overview, top 500 | 30.1 -> 18.3 | 257.1 -> 187.7 |
| search by name | 16.7 -> 6.4 | 108.4 -> 9.4 |

Curated-orphan check on a file with N incoming edges, traversal from the node
against an index on `orphaned` per relationship type: 12.0 against 2.5 ms
(N = 16,000), 106.1 against 1.3 ms (N = 200,000).
