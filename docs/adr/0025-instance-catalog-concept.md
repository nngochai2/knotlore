# 0025 — Instance: a catalog concept over the shared graph, not a partition

## Status
Accepted

## Context
A "My instances" page was proposed to list "the created databases." Neo4j is a single shared graph with no per-source partitioning (§6.5, "one driver, one door"); Neo4j Community edition doesn't support multiple databases; there is no ChromaDB sink yet (Phase 5, issue #14, not built). Spec §2 explicitly rules out multi-tenancy and auth beyond a single shared instance. Resolved via `/grill-with-docs`.

## Decision
- **Instance** (see [CONTEXT.md](../../CONTEXT.md#instance)) is a new, Loom-native catalog concept: a named, saved recipe of **source type + source path + sink(s)**, owning a history of job runs against it. It is purely a UI/bookkeeping layer over the existing single shared Neo4j (and future single shared Chroma) — it does **not** reopen multi-tenancy or give Loom multiple physical databases.
- **Identity = source type + source path + sinks only.** The rule config used is not part of an instance's identity and can change freely across re-runs — editing rules and re-ingesting keeps the same instance and its history.
- **Duplicate instances are blocked.** Creating a second instance with the identical (source type, source path, sinks) tuple as an existing one is rejected.
- **No graph partitioning.** Nodes and edges are not tagged with an `instance_id`; `GET /graph/subgraph` and the Rules preview are unchanged. Graph data remains attributable only via existing `source_doc` provenance.
- **Every job now belongs to an instance.** `jobs.instance_id` is a `NOT NULL` foreign key — there is no more anonymous/ad-hoc run. If a user starts a run without naming an instance, one is auto-named from the source path (e.g. "Documents folder — q3-vendor-docs").
- **Deleting an instance is catalog-only.** It removes the instance's bookkeeping (name, config link, job history) but never touches the graph/vector data its runs wrote — Loom has no way to identify that subset of the shared graph to delete it. This mirrors how orphaned content already works (§6.3): data no longer attributed to anything active just sits there until a correction or re-ingestion addresses it.

## Consequences
- New `instances` table (`id`, `name`, `source_type`, `source_path`, `sinks`, `created_at`, `updated_at`) with a uniqueness constraint on `(source_type, source_path, sinks)`; `jobs` gains `instance_id NOT NULL REFERENCES instances(id)`.
- New API surface: `POST /instances`, `GET /instances`, `GET /instances/{id}`, `PATCH /instances/{id}` (rename), `DELETE /instances/{id}` (catalog-only); `POST /jobs` now takes `{instance_id, config_id}` instead of raw source/sink fields (spec §8 amended).
- `kg-schema` (§5), the Neo4j write path, and `GET /graph/subgraph` are untouched — this stays a small, additive feature, not a re-architecture.
- If per-instance graph filtering is ever wanted, that is a separate, much larger decision (schema versioning, backfill, API growth) and needs its own ADR — do not bolt it on here.

## Amendment (2026-12-22, #94)
Hash bookkeeping is per Instance. `doc_hashes` is keyed by `(instance_id, doc_id)`, not by source type, so a run only skips or removes its own Instance's documents. Keyed by source type, a second Instance's run treated every document of the first as removed and deleted it from the graph.

- Deleting an instance also deletes its `doc_hashes` rows. The graph is still untouched.
- `cli.py ingest --db` records its run under the instance with the same identity, creating it under the automatic name if there is none. It records no job.
- Rows written before this change belong to no instance and are dropped, so each instance's next run re-ingests everything once.
- There is still **no graph partitioning**. Obsidian and docx `doc_id`s are hashes of the source-relative path, so two folders with the same layout share ids, and therefore nodes (#105).

## Amendment (2026-12-23, #125)
A folder source's path can be changed (`PATCH /instances/{id}` with `source_path`), so an Instance follows a folder that was moved or renamed. Identity is still source type + source path + sinks, so the new path must not be another Instance's.

- **Kept:** the Instance's id, name, job history and hash rows. Nothing is written to the graph.
- **The next run** compares the new folder with what was recorded: unchanged documents are skipped, and documents not in the new folder are removed as usual ([ADR-0008](0008-doc-removal-triggers-cleanup.md)).
- **Folder sources only** (Obsidian, docx). An Azure DevOps path is the project URL, which its ids include.
- **Not while a job runs.** A job row can stay `running` after the server stops mid-job; with nothing running it, it doesn't count.

## Amendment (2026-12-23, #105, [ADR-0044](0044-per-instance-source-keys.md))
An Obsidian or docx Instance stores a **source key** that is part of its documents' ids, so two folders with the same layout no longer share nodes. Identity is still source type + source path + sinks.

- Ids now depend on the Instance. Nodes and edges are still not tagged with an `instance_id`, and the graph is not partitioned.
- Deleting an instance still never touches the graph, but its key is remembered for `(source type, path)`, so recreating it gives the same ids.

## Amendment (2026-12-25, #125)
For folder sources (Obsidian, docx), the source path in an Instance's identity is the folder it names, not the text typed, so two spellings of one folder are one path (symlinks are not resolved, and cli.py matches a stored relative path only as typed). Instances already stored under two spellings are left as they are.

## Amendment (2026-12-31, #211)
An Instance's page lists its documents, so their latest state is kept per Instance in `doc_states`, written with the hash rows: the warning of the last reading, or the error of the last attempt. A document that has never read has a state and no hash row. An upgrade fills the table from the job history.

- A run drops the state of documents it didn't find, after its removals. A run that finds none does so only when told the source is empty (`allow_empty_source`): where nothing is recorded it still succeeds ([ADR-0008](0008-doc-removal-triggers-cleanup.md)), and the list is left as it was.
- Deleting an Instance deletes its states.

## Amendment (2027-01-01, #212)
An upload source's `source_path` is a folder Knotlore makes, which can't be changed by hand. Deleting the Instance also sets its files aside for 30 days. See [ADR-0051](0051-documents-uploaded-from-the-browser.md).
