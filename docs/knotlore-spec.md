# Knotlore — Project Specification

> **Audience:** Claude Code (implementation agent) and human reviewers.
> **Status:** v1.1 — amended for the Knotlore v0.1 scope (ADR-0027–0036). v1.0 was the Loom write-path spec.
> **Product name:** **Knotlore** — *give your AI assistant the requirements and history your code doesn't contain* ([ADR-0027](adr/0027-product-positioning-knotlore.md)). "Loom" was the working name of the write path. The product, repo, package and settings were renamed in #36; where this spec still says "Loom", read it as Knotlore's ingestion side.

---

## 1. Context and motivation

We have an existing internal tool, **NAA**, which grew to cover document parsing (Obsidian, docx), knowledge-graph ingestion, *and* MCP server hosting/configuration. It has become scattered: the write path (batch parsing, human-in-the-loop config) and the read path (long-running MCP services consumed by agents) were bundled into one app with one UI, and neither is served well.

Loom was first built as the write path alone, with NAA slimmed down to the read path separately. That split is superseded: **Knotlore is one product in one repo, grown from Loom** ([ADR-0028](adr/0028-one-product-loom-base-naa-read-side-merged-in.md)). NAA's knowledge-graph MCP server and its MCP plugin management move in; NAA's parsing code is retired, not ported again.

**Audience:** teams maintaining long-lived systems whose real requirements live in documents, not code. **First use case:** requirements traceability — spec/requirement ↔ issues ↔ commits/files ("which requirements does this file touch, where are they specified, and which issues changed them?"). The knowledge layer (ingestion + graph + knowledge MCP) is the product; the control-plane UI is supporting infrastructure (ADR-0027).

The engineering boundary survives inside the product. **Ingestion and the MCP server are separate processes that never communicate directly. The database is the contract**: ingestion writes to Neo4j; the MCP server reads from it. The shared graph schema (`kg-schema`) is the only coupling point and is treated as a versioned artifact (see §5). The MCP server never imports pipeline code.

**Public material is generic** (ADR-0027): no employer documents, schemas, rule files, system or company names. Demos and fixtures use synthetic data.

### Existing assets to reuse (lift, do not rewrite)

> **Corrected after grilling against the actual NAA source** (`D:\Cloned Projects\NAA`) — see [ADR-0001](adr/0001-lift-deterministic-extraction-not-llm.md). The extraction logic in NAA is **deterministic, regex/rule-based** — not LLM-based. There is no Obsidian CLI anywhere in NAA, no LlamaIndex usage in `pipeline/` or `webapp/`, and no benchmark harness matching an F1/KGGen/MINE-1 methodology. The mess in NAA is in the glue and the shell, not the core — that part of the original claim holds; the *mechanism* claim didn't.

- **Obsidian ingestion** — `NAA/pipeline/src/parser.py` + `config.py`: hand-rolled regex over raw `.md` text (wikilinks, a custom non-YAML header). Lift this as-is. Vault-specific classification config (folder→type map, keyword signals, relationship-inference keywords, included folders) moves into per-config YAML rather than staying hardcoded — see [ADR-0004](adr/0004-classification-rules-in-yaml-config.md).
- **docx extraction** — `NAA/webapp/src/docx_generic_parser.py` (`DocxRuleParser`): reads a YAML rule file and applies regex patterns to table rows. Lift this. Only the generic parent-link path is lifted, not NAA's project-specific `Flow → UseCase → Document` hierarchy or its unused `SqlView`/`OraclePackage` machinery — see [ADR-0006](adr/0006-generic-docx-parent-link-only.md).
- **Neo4j schema mapping** — NAA's real vocabulary seeds Loom's fixed, versioned entity/relationship enum; it is not lifted wholesale (docx's `BR` type is project-specific and excluded). See [ADR-0002](adr/0002-fixed-versioned-schema-not-dynamic-labels.md) and [ADR-0003](adr/0003-schema-vocabulary-source.md).

Source paths (resolved — no longer HUMAN INPUT REQUIRED):
- Obsidian: `NAA/pipeline/src/parser.py`, `NAA/pipeline/src/models.py`, `NAA/pipeline/src/config.py`
- docx: `NAA/webapp/src/docx_generic_parser.py`, example rule file `NAA/parsing-rules/br_requirements.yml`
- Neo4j writes: `NAA/pipeline/src/graph.py` (only `upsert_notes`/`upsert_relationships`/generic `upsert_requirements` are live — SQL/Oracle-specific methods are dead code, not lifted)

Treat these as read-only references; copy code into Loom's structure, adapting to the adapter protocols in §4.

---

## 2. Goals and non-goals

### Goals (the entire product)

Ingestion is **one pipeline** with pluggable sources and sinks. Core features:

1. Parse documents (docx first; xlsx/pptx later) into a **graph database** (Neo4j).
2. Parse an **Obsidian vault** into the graph database.
3. Ingest an **Azure DevOps Server** (on-prem, 2019+) project into the graph database: work items, the TFVC changesets associated with them, and unified diffs attached to them, linked to the files they change and the requirements they cite ([ADR-0035](adr/0035-azure-devops-server-tracker-tfvc-changesets-and-attached-diffs.md), superseding [ADR-0030](adr/0030-traceability-sources-git-history-and-issue-tracker.md)'s Jira and git-history choice). Read-only: ingestion never writes to the tracker.
4. Serve the graph to AI assistants through the **knowledge MCP server** (Streamable HTTP) with **traceability-shaped tools** ("which requirements does this file touch", "where is requirement X specified and which issues/commits changed it") rather than raw graph lookups ([ADR-0034](adr/0034-v0-1-release-scope-and-quickstart-criterion.md)).
5. **MCP plugin manifest v1** with support tiers: the control plane starts, stops, health-checks and registers MCP plugins, including external servers by URL ([ADR-0031](adr/0031-mcp-plugin-manifest-v1-and-support-tiers.md); tier list per ADR-0035).
6. Parse documents into a **vector database** (ChromaDB first) — **after v0.1** (ADR-0034).

Side features:

7. **User-friendly parsing-rule configuration** — a form-based editor generated from a JSON Schema of the YAML config format, with **live extraction preview** against a sample document. YAML remains the source of truth on disk.
8. **Graph correction canvas** — a Cytoscape.js view (ADR-0042) where a user can create, retype, and delete relationships. Framed strictly as a *correction loop for extraction errors*, not a general graph editor. **After v0.1** (ADR-0034).
9. **Opt-in LLM-based prose extraction** — for docx documents' free-text sections (prose paragraphs, non-tabular content) that regex cannot meaningfully extract structured entities from. Runs against a local model (Ollama) only — no document content ever leaves the machine. Additive alongside regex extraction, not a replacement; see [ADR-0018](adr/0018-llm-prose-extraction-narrows-adr-0001.md)–[ADR-0022](adr/0022-partial-success-on-prose-extraction-failure.md). It stays opt-in and **off in the quickstart**: all core extraction and linking is deterministic (ADR-0027).

### Non-goals (hard boundaries — do not implement, do not scaffold "for later")

- ❌ Document storage, versioning, folders, or file permissions. Knotlore *points at* documents; it never becomes a document manager.
- ❌ A general-purpose MCP hub. Knotlore hosts its own knowledge MCP and can start, stop and register MCP plugins (ADR-0028, ADR-0031) — nothing more: no per-tool policy, proxying or marketplace features.
- ❌ A code graph. Code structure (classes, methods, call graphs) is never ingested; the graph holds only what an agent can't recover from the repository, and traceability ends at the file ([ADR-0029](adr/0029-no-code-graph-graph-holds-what-agents-cannot-derive.md)). Commits and file paths enter the graph only as link targets.
- ❌ Write actions on trackers during ingestion. Creating or updating issues belongs to optional MCP plugins (ADR-0030).
- ❌ Multi-tenancy, auth beyond a single shared instance, SharePoint integration. Knotlore targets a shared team server on a trusted network with no per-user auth in v0.1; every service binds to `127.0.0.1` unless the operator opts in to network exposure through one documented setting ([ADR-0032](adr/0032-trusted-network-deployment-localhost-default.md)). (The Instances page, [ADR-0025](adr/0025-instance-catalog-concept.md)/[ADR-0026](adr/0026-instances-nav-tab-amends-shell.md), is a catalog over this one shared instance, not an exception to this line — see [CONTEXT.md](../CONTEXT.md#instance).)
- ❌ A visual drag-and-drop rule builder. The form editor + preview (§7) is the ceiling for config UX in v1.
- ❌ General node CRUD in the graph canvas. v1 correction scope is **relationships only** (create/retype/delete). Node label/property editing is deferred.

---

## 3. Tech stack (fixed — do not substitute)

| Layer | Choice | Notes |
|---|---|---|
| Backend | Python 3.11+, FastAPI | |
| Graph DB | Neo4j Community Edition (self-hosted), `neo4j` bolt driver | Driver lives in exactly one module (§4) |
| Vector DB | ChromaDB | Sink added in Phase 5 only — after v0.1 (ADR-0034) |
| Tracker access | `httpx` against the Azure DevOps Server REST API (WIQL, `api-version 5.0`) | Fixture mode is an injected `httpx` transport serving recorded files, not a second code path (ADR-0035) |
| MCP transport | Streamable HTTP | SSE is deprecated in the MCP spec; servers moving in from NAA migrate (ADR-0031) |
| Operational store | SQLite | Jobs, hashes, correction log — never in Neo4j |
| Extraction | Stdlib `re` (regex) for tabular content; opt-in local LLM (Ollama) for prose content | Regex is deterministic, rule-driven — see [ADR-0001](adr/0001-lift-deterministic-extraction-not-llm.md). Prose extraction is additive and opt-in per rule file — see [ADR-0018](adr/0018-llm-prose-extraction-narrows-adr-0001.md)–[ADR-0022](adr/0022-partial-success-on-prose-extraction-failure.md) |
| Local LLM serving | Ollama (self-hosted, `docker-compose`) | HTTP-local only — document content never leaves the machine. See [ADR-0019](adr/0019-ollama-local-llm-serving.md) |
| Frontend | React + Vite + TypeScript + Tailwind | |
| Graph rendering | Cytoscape.js (ADR-0042; NVL's license allows it only with Neo4j Aura or Neo4j's commercial products) | Lazy-loaded with the pages that draw graphs |
| Rule form | react-jsonschema-form (or equivalent JSON-Schema-driven form lib) | |
| API client | Generated from FastAPI's OpenAPI schema, never hand-written | A backend contract change that breaks the frontend fails at typecheck in CI ([ADR-0033](adr/0033-frontend-adrs-apply-product-wide-generated-api-client.md)) |

**Security invariant:** the bolt driver and all DB credentials live exclusively in server-side processes (the backend and the knowledge MCP server). The browser never connects to Neo4j directly.

---

## 4. Architecture

### 4.1 Pipeline (the core abstraction)

```
[SourceAdapter] → [Extraction] → [RuleEngine] → [SinkAdapter(s)]
```

Everything is one pipeline. Obsidian, docx and Azure DevOps Server are source adapters; Neo4j vs ChromaDB are sink adapters; "parse to both" is two sinks on one extraction output. Every source gets the same incremental, curated-immunity and tombstone behaviour (§6). Ingestion plugins are not a formal contract in v0.1: new sources implement this internal `SourceAdapter` protocol (ADR-0031).

```python
# pipeline/sources/base.py
class SourceAdapter(Protocol):
    source_type: str  # "obsidian" | "docx" | "azure_devops" | ...

    def discover(self, source_path: str) -> list[SourceDoc]:
        """Enumerate documents. SourceDoc carries path, doc_id, content_hash.
        All of them or none: a document left out is treated as removed (§6.1),
        so a source that can't be read in full raises (#122)."""

    def load(self, doc: SourceDoc) -> LoadedDoc:
        """Read one document into text + structural metadata.
        For Obsidian: wikilinks are emitted as explicit edges here,
        tagged origin='explicit' — they bypass extraction inference."""
```

```python
# pipeline/sinks/base.py
class SinkAdapter(Protocol):
    sink_type: str  # "neo4j" | "chroma" | "dryrun"

    def write(self, doc_id: str, result: ExtractionResult) -> SinkReport: ...
    def delete_non_curated_for_doc(self, doc_id: str, *, keep: Collection[str] = ()) -> DeleteReport:
        """Remove origin='extracted' AND origin='explicit' elements sourced
        from doc_id, skipping any that are tombstoned as deleted (§6.4).
        Never touches origin='curated'. See §6.1, §6.2, ADR-0009, ADR-0010."""
```

```python
# pipeline/core.py
class Pipeline:
    def run(self, source: SourceAdapter, source_path: str,
            sinks: list[SinkAdapter], config: ParsingConfig,
            progress: ProgressCallback) -> JobResult:
        # 1. discover docs; compare content_hash and config fingerprint against
        #    SQLite → skip unchanged (§6.1)
        # 2. per changed doc: load → extract → apply rules
        # 3. per sink: delete_non_curated_for_doc(doc) → write(result)
        # 4. diff discovered doc_ids against SQLite's previously-seen set;
        #    for each doc_id now missing, treat as removed: delete_non_curated_for_doc(doc)
        #    on every sink, then drop its SQLite hash-table row (ADR-0008)
        # 5. detect orphaned curated edges (§6.3) → include in JobResult
        #    with the adapter's warnings about the whole run (below)
        # 6. record hashes + per-doc status (including "removed") in SQLite
```

**Run warnings:** some things worth telling a user are about the whole run, not one document, and a document's warning is lost on the next run when the document is skipped as unchanged. A source adapter that has any implements `run_warnings()` (`WarningSource` in `pipeline/sources/base.py`). The pipeline calls it right after `discover`, on every run, and returns them in `JobResult.warnings`. They are saved with the job's result, returned by the Jobs API, printed by `cli.py` and shown on the job's pages. They don't change the job's status.

**Design test:** the `preview` endpoint (§8) must be implementable as `Pipeline.run` with a `DryRunSink` that collects instead of writes. If preview needs a separate code path, the abstraction has failed — fix the abstraction.

### 4.2 Repository layout

```
loom/
├── backend/
│   ├── app/
│   │   ├── main.py
│   │   ├── api/
│   │   │   ├── jobs.py
│   │   │   ├── configs.py
│   │   │   └── graph.py
│   │   ├── pipeline/
│   │   │   ├── core.py
│   │   │   ├── types.py            # SourceDoc, LoadedDoc, ExtractionResult, JobResult
│   │   │   ├── sources/{base,obsidian,docx}.py, sources/azure_devops/   # package: adapter, client, config, diff, paths, fixtures
│   │   │   ├── extraction/{chunking,entities,prose_llm}.py   # prose_llm.py: Phase 6, ADR-0018 — calls Ollama, never core.py or other sources
│   │   │   ├── rules/{engine,schema}.py
│   │   │   └── sinks/{base,neo4j,vector,dryrun}.py
│   │   ├── jobs/{runner,store}.py
│   │   ├── plugins/{manifest,catalog,supervisor,credentials,health,store}.py   # ADR-0039
│   │   └── db/neo4j_client.py      # the ONLY module importing the bolt driver
│   ├── cli.py                      # Phase 1 entry point: run pipeline without API/UI
│   └── tests/
│       └── fixtures/               # mini Obsidian vault + sample docx files
├── frontend/
│   └── src/
│       ├── pages/{Landing,Ingest,Rules,Graph,Instances,Plugins}.tsx
│       ├── components/
│       └── api/                    # generated from OpenAPI (ADR-0033)
├── knowledge-mcp/                  # the core plugin: knowledge MCP server + plugin.yml (ADR-0038)
├── plugins/
│   ├── manifest.schema.v1.json     # plugin manifest JSON Schema (ADR-0039)
│   └── azure-devops/               # one folder per plugin, each with its plugin.yml
└── kg-schema/
    ├── schema.json                 # source of truth (§5)
    ├── __init__.py                 # Python constants derived from schema.json
    └── VERSION
```

`kg-schema/` is the contract both processes import: the pipeline writes against it and the knowledge MCP server reads against it. Write it so it can be extracted into a standalone package (no imports from `app/`).

---

## 5. The schema contract (`kg-schema`)

`schema.json` defines, versioned (current: **1.3.0**). Rule files and source adapters map their output onto an entity/relationship type already in this enum — they never declare a Neo4j label directly (see [ADR-0002](adr/0002-fixed-versioned-schema-not-dynamic-labels.md)):

- **Entity types:**
  - *Obsidian* (seeded from NAA's real classifier — see [ADR-0003](adr/0003-schema-vocabulary-source.md)): `ARCHITECTURE`, `CONVENTION`, `TASK`, `BUSINESS_TERM`, `NOTE`, `TAG`.
  - *Knowledge* (1.3.0, ADR-0003 amendment): `RULE` (a business rule or invariant, with an optional `basis`: `regulatory | business | technical`), `FLOW` (an end-to-end business process) and `DECISION` (a "why we did X" record). A vault reaches them through its config's `subfolder_type_map` or `type_signals`, whose types are checked against this enum when the config is saved.
  - *Docx*: `REQUIREMENT` (added in 1.1.0 with the first docx rule file). It is the generic type; project-specific labels such as NAA's `BR` are ID *prefixes* matched by the rule file's `id_pattern`, never types (ADR-0030).
  - *Traceability* (1.2.0, [ADR-0036](adr/0036-traceability-types-and-shared-entity-nodes.md)): `ISSUE` (tracker-agnostic; carries `tracker`, e.g. `azure-devops`, and `kind`, e.g. Bug/Task/PBI — an Azure DevOps work item), `COMMIT` (a git commit or a TFVC changeset alike; carries `vcs: git | tfvc` and its native id), `SOURCE_FILE` (keyed by code root + normalised repo-relative path; raw paths kept as properties — ADR-0035).
- **Relationship types:**
  - *Lifted from NAA's wikilink-context keyword map:* `DEPENDS_ON`, `EXTENDS`, `USES`, `CONNECTS_TO`, `IMPLEMENTS`, `RELATES_TO`, `FIXES`, `RESOLVES`, `CAUSED_BY`, `FOLLOWS`, `VIOLATES`, `LINKS_TO` (default when no keyword matches), `TAGGED_WITH` (tag-section wikilinks).
  - *Traceability (1.2.0):* `REFERENCES` (commit → issue: a changeset associated with a work item) and `CHANGES` (commit → source file, and issue → source file from an attached diff). Both are `origin: explicit` and carry a **`via`** property recording link provenance (`changeset 123`, `attachment fix.diff`). The wikilink-derived types are not reused for these, because they claim meaning the source never states.
- **Requirement references are a property, not an edge.** `ISSUE` and `COMMIT` nodes carry `requirement_ids` (normalised IDs matched with the docx rule file's `id_pattern`). The knowledge MCP joins them to `REQUIREMENT.req_id` at query time, so the link works whatever order the work item and the spec were ingested in (ADR-0036).
- **Shared entity types** (`shared_entity_types`; 1.2.0: `SOURCE_FILE` only). A shared node is linked to by many documents and **owned by none**: it is written without `source_doc` and `content_hash` (written as `null`, which also strips an owner a pre-1.2.0 write left behind), so no document's cleanup deletes it, and it is garbage-collected once no relationship is left on it (§6.7). Edges into a shared node are still owned by the document that wrote them.
- **Mandatory properties on every node and relationship written by the pipeline:**

| Property | Type | Values / notes |
|---|---|---|
| `origin` | string | `extracted` (inferred by pipeline) · `explicit` (ground truth from source, e.g. wikilinks, changeset associations, diff headers) · `curated` (created/edited by a human in the canvas) |
| `source_doc` | string | doc_id of originating document; absent on `curated` and on shared entity types |
| `content_hash` | string | hash of source doc at write time; absent on `curated` and on shared entity types |
| `rule_id` | string | id of the parsing rule that produced it; absent on `explicit`/`curated` |
| `schema_version` | string | value of `kg-schema/VERSION` at write time |
| `created_at` / `updated_at` | ISO 8601 | |

Adding new entity/relationship types (or new shared entity types) later is a schema-version bump. The Python constants module is generated from (or validated against) `schema.json` in CI — the JSON is authoritative. The knowledge MCP server reads against the same `kg-schema`; it is the only contract between ingestion and the MCP server (ADR-0028).

---

## 6. Behavioral invariants (the rules that keep this sane)

### 6.1 Incremental by default
Every job computes `content_hash` per discovered document and compares against SQLite, among the running Instance's own rows (§6.6). A doc is **skipped**, and reported as such, when its content and the rules it was read with are both unchanged: its `content_hash`, its **config fingerprint** (the source's parsed config without the config's own `name`, and the adapter's parser version) and, with prose extraction, the model and prompt version all match its row (ADR-0020). Every other doc is processed: `delete_non_curated_for_doc` then `write`, including one with no hash row, which the graph may already hold. The nodes about to be written again are kept (stripped of their old properties), so other documents' edges into them survive. A document removed from the source entirely (no longer found by `discover()`) is treated the same way — `delete_non_curated_for_doc` runs against it and its SQLite hash-table row is dropped (see ADR-0008). There is no separate "full re-ingest" button in v1; deleting the SQLite hash table is the escape hatch for a from-scratch rebuild.

One write reaches into skipped documents (#109, ADR-0008). When a run records a document the Instance had no hash row for, and the source resolves links against the other documents found (Obsidian), the unchanged documents are read again and only their links into the new ones are written, after the run's other writes and through the tombstone filter. They are still reported as skipped. If that pass fails or is cancelled, the next run completes it; a failure shows as a warning on the document it couldn't read or write.

`delete_non_curated_for_doc` removes both `origin: extracted` **and** `origin: explicit` elements sourced from the doc (e.g. a wikilink removed from a note's body is cleaned up on re-ingestion, not left stale forever — see ADR-0009). `origin: curated` is never touched, and any edge tombstoned per §6.4 is skipped on rewrite rather than recreated. Shared entity nodes are never matched by it, since they have no `source_doc`; they are garbage-collected instead (§6.7).

For the Azure DevOps Server source, a "document" is **one work item** (owning its `ISSUE` node, its diff-derived `CHANGES` edges and its `requirement_ids`) or **one changeset** (owning its `COMMIT` node and that commit's `REFERENCES`/`CHANGES` edges). A work item's content hash is its revision (`rev:<n>`); a changeset's names the revisions of the in-scope work items linking it, and `discover()` lists every work item before any changeset, so a changed work item's changesets re-ingest after its `ISSUE` node is rebuilt and rewrite their `REFERENCES` edges. If a work item fails, the changesets it links are held back with it. A work item that leaves the instance's query is treated as a removed document; one the query returns but the server can't fetch fails discovery instead (ADR-0035, ADR-0036, ADR-0037).

### 6.2 Curated is immune
Elements with `origin: curated` survive every re-ingestion, unconditionally. If a re-parse produces an extracted or explicit edge duplicating a curated edge (same endpoints + type), **the curated edge wins** and the duplicate is not written. Correspondingly, `POST /graph/relationships` (§8) MERGEs on `(from_id, to_id, type)`: creating a relationship over an already-existing edge of that type **promotes** it to curated rather than creating a parallel duplicate (see ADR-0011).

### 6.3 Orphans are flagged, never auto-deleted
If re-ingestion (including a doc-removal cleanup, §6.1) removes a node that a curated edge depends on, do **not** delete the curated edge and do not silently keep a dangling reference. Mark the edge `orphaned: true`, surface it in the `JobResult`, and let the human resolve it in the Graph page. Automation never overrules a person silently.

"Removes a node" means the node is gone **after the document's rewrite**, not that cleanup touched it first. Cleanup keeps a node alive only to hold a curated edge and marks it `unbacked: true`; a rewrite that produces the node again clears the marker, clears `orphaned` on the edges whose both ends are backed again, and drops those edges from the job's orphan list.

### 6.4 Corrections are logged, and deletions are tombstoned
Every canvas action writes to the SQLite `corrections` table **before** the graph write:

```sql
corrections(id, timestamp, action /* create|retype|delete */,
            rel_type, from_node_id, to_node_id,
            originating_rule_id /* nullable — the rule that created the edge being corrected */)
```

Purpose: per-rule correction-rate analytics later ("rule X has a 30% correction rate"). No analytics UI in v1 — just capture the data.

A `delete` correction is durable across re-ingestion: it acts as a **tombstone** that `delete_non_curated_for_doc`'s rewrite step consults, so a human's deletion of an extracted or explicit edge isn't silently undone the next time its source doc is reprocessed and would otherwise still produce it. This is symmetric with §6.2's curated-wins rule for creates/retypes (see ADR-0010). Phase 4's gate (§10) includes asserting that a deleted edge stays deleted across a subsequent re-ingestion.

### 6.5 One driver, one door
Within the backend, all Cypher goes through `db/neo4j_client.py`. Sinks and API modules call it; nothing else in the backend imports the driver. The knowledge MCP server is a separate process that only reads the graph; it has its own single driver module (`knowledge-mcp/knowledge_mcp/graph.py`, every query in a read transaction) and never imports backend or pipeline code (ADR-0028, ADR-0038).

### 6.6 Instances are a catalog, not a partition
An **Instance** ([ADR-0025](adr/0025-instance-catalog-concept.md)) is identified by source type + source path + sink(s) only — the rule config is mutable across its history. An Obsidian or docx Instance also stores a **source key**, hashed with each relative path into its `doc_id`s and node ids, so two folders with the same layout share no node; it is decided at the first run, and Instances that had run before keys keep an empty one and their old ids ([ADR-0044](adr/0044-per-instance-source-keys.md)). `cli.py split-ids` moves one of two such Instances that collide to ids of its own, renaming in place. For Azure DevOps Server, the "source path" is the project URL, **collection + project** (or `fixture:<dir>` for recorded fixtures); the area-path/WIQL filter lives in the source config (ADR-0037). Every job belongs to exactly one instance (`jobs.instance_id`, `NOT NULL`); there is no more anonymous run. Hash rows belong to an instance, so one instance's run never skips or removes another's documents. Deleting an instance removes only its catalog bookkeeping — name, config link, job history, hash rows — never the graph/vector data its runs wrote, since nodes/edges carry no `instance_id` tag. See [CONTEXT.md](../CONTEXT.md#instance).

### 6.7 Shared nodes are owned by none, and collected when unlinked
A node of a shared entity type (§5) is written with no `source_doc`/`content_hash`, so no document owns it. At the end of each `delete_non_curated_for_doc` call, every shared node that the call left with no relationships is deleted with a plain `DELETE` (not `DETACH DELETE`), so a node still holding any edge — curated or not — can't be removed. This keeps work item A's links into a file intact when work item B, which links the same file, is re-ingested ([ADR-0036](adr/0036-traceability-types-and-shared-entity-nodes.md)).

### 6.8 Both link sources are kept
When a TFVC changeset and an attached diff both link a work item to files, **both** links are written, each with its own `via`. Knowledge MCP tools return the union and show where each link came from; a disagreement between delivered and checked-in scope is information, not noise (ADR-0035).

### 6.8 One shared node label, upgraded before writing
Every node Knotlore writes carries `_Knotlore` besides its entity type, indexed on `id` and `source_doc`, and every relationship type is indexed on `source_doc` and `orphaned`, so no lookup scans the graph ([ADR-0050](adr/0050-shared-node-label-and-graph-upgrade.md)). It is not an entity type and is never reported as one. Before every run that writes to the graph, unlabelled Knotlore nodes are labelled and missing indexes created; if that fails, the run stops and writes nothing. Reads never upgrade: they use the label only when every node has it. Needs Neo4j 5.23 or later.

---

## 7. Parsing-rule configuration

- Configs are **YAML files on disk**, the source of truth. The API reads/writes them; the UI never invents a second format.
- `pipeline/rules/schema.py` defines a **JSON Schema** for the config format, derived from NAA's real rule-file shape (`NAA/parsing-rules/br_requirements.yml`, lifted per [ADR-0001](adr/0001-lift-deterministic-extraction-not-llm.md)) — not chunking parameters. See `id`/`rule_id` in [CONTEXT.md](../CONTEXT.md#rule-id).
- The Rules page renders a form **generated from the JSON Schema**. Validation errors surface inline before save.
- **Live preview** is the centerpiece: user picks a fixture or uploads a sample doc, the backend runs the real pipeline with `DryRunSink`, and the UI shows extracted entities and relationships (as a graph with a table drawer, ADR-0024 and ADR-0042). Rule editing without preview is the failure mode this feature exists to eliminate — "writing YAML blind and discovering it's wrong after a 20-minute run."

Config shape (resolved against NAA's real format — see [CONTEXT.md](../CONTEXT.md#rule-file)):
- **Docx rule files:** `id_pattern`/`id_format` (item-id recognition), `title_from`, `category_signals` (regex, all matches collected), `named_extractions` (regex with `group`/`transform`/`filter`/`deduplicate`/`sort`), `context` collection flags, and an optional ordered `layouts` list saying how requirements are written: tables (columns by header names or numbers), a small table each, headings, or paragraphs that start with the ID, each with its own `id_pattern`/`id_format`/`id_flags` if need be (see [ADR-0049](adr/0049-one-word-source-several-layouts.md)). Each `layouts` entry, `category_signal` and `named_extraction` carries a stable `id` in addition to its editable `name` (see below).
- **Docx `context.prose_extraction` (opt-in, default off):** `enabled`, a stable generated `id` (same pattern as above), `target_entity_types`/`target_relationship_types` (subsets of `kg-schema`'s enum). Runs a local LLM (Ollama) over the same prose text already collected by `context.include_paragraphs`/`include_non_br_tables`, alongside — not instead of — the regex path above. See [ADR-0018](adr/0018-llm-prose-extraction-narrows-adr-0001.md).
- **Obsidian source config:** folder→entity-type mapping, fallback keyword signals, relationship-inference keywords, and which vault folders to scan — moved out of NAA's hardcoded Python into this same per-config YAML (see [ADR-0004](adr/0004-classification-rules-in-yaml-config.md)). An optional `frontmatter` section (`type_key`, `type_map`, `property_keys`) also reads a note's YAML frontmatter for its type, status and properties, taking precedence over the folder map and keyword signals (see [ADR-0043](adr/0043-obsidian-frontmatter-typing-and-properties.md)).
- **Azure DevOps Server source config** (ADR-0035): the filter (`area_paths`, matched with `UNDER`, and an optional `wiql_where` clause); `auth`, which holds the **names of environment variables**, never secrets: `pat_env` (a personal access token, the documented path) or `username_env`/`password_env` with `scheme: ntlm` (default) or `basic` (ADR-0037); `ca_bundle` and `verify_tls` (`false` adds a warning to every document); per-process-template `fields` overrides; `code_roots` (**prefix mappings** that normalise TFVC server paths, diff paths and checkout paths to one code root + repo-relative path) and `diff_code_root`; `diff_globs` (default `*.diff, *.patch`); `max_attachment_bytes`; and `requirement_id` (`pattern`/`flags`/`format`, with the same meaning as the docx rule file's `id_pattern`/`id_flags`/`id_format`, but unanchored, for scanning work item text and changeset comments). Spec documents attached to a work item are recorded as `attachment_names`/`attachment_md5s` and joined to ingested documents by filename or content hash at query time. It gets a JSON Schema so the Configs API and the Rules page can edit and preview it like any other config (ADR-0030).
- No chunking parameters. Regex rules take no LLM prompts and remain deterministic pattern matching (ADR-0001); the opt-in `prose_extraction` block above is the one exception, scoped to prose content only.

**Rule IDs must be stable across edits** — they are the join key for correction analytics (§6.4). Each `layouts` entry, `category_signal` and `named_extraction` gets a separate, generated `id` field independent of its editable `name`; the Rules page form never lets renaming change the `id`. See [ADR-0005](adr/0005-stable-rule-id-separate-from-name.md).

---

## 8. API surface (complete — do not grow without spec change)

Every route below is served under `/api` (so `POST /api/jobs`), next to `GET /api/health`; the built UI is served from `/` by the same process (ADR-0040). `config_id` is a configs-store id (a file stem from `GET /configs`); an unknown id is a 404.

```
POST   /jobs                      {instance_id, config_id} → {job_id}
GET    /jobs                      → job history (paginated); ?instance_id= filters to one instance
GET    /jobs/{id}                 → status, progress %, per-doc results, run warnings
                                    (skipped | updated | failed | orphan-flags)
POST   /jobs/{id}/cancel

POST   /instances                 {name?, source_type, source_path, sinks[]} → {instance_id}
                                    (name auto-generated from source_path if omitted; rejects
                                    a duplicate (source_type, source_path, sinks), ADR-0025,
                                    a folder path by the folder it names, symlinks not resolved;
                                    with 409 {detail: {message, existing_instance_id}}, #75)
GET    /instances                 → list, most-recently-run first
GET    /instances/{id}            → source_type, source_path, sinks, latest job summary
                                    (both carry last_job_outcomes {updated, skipped, removed,
                                    failed}; null with no job, or no result yet, #106)
PATCH  /instances/{id}            {name?, source_path?}, at least one → rename, or point a
                                    folder source at its moved folder (ADR-0025, #125). 422 for
                                    Azure DevOps; 409 {detail: {message, existing_instance_id}}
                                    for another Instance's path; 409 while a job runs
DELETE /instances/{id}            → catalog-only (ADR-0025); underlying graph/vector data untouched
GET    /instances/{id}/documents  ?q=&state=all|problems&limit=&offset= → {documents[], total, counts}:
                                    each document's latest state (read | warning | failed), its
                                    warning or error and when it was last read (#211)

GET    /configs                   → list rule sets
GET    /configs/{id}
POST   /configs                   (validated against JSON Schema)
PUT    /configs/{id}
POST   /configs/{id}/preview      multipart {sample: fixture_id | uploaded file, data?: unsaved config as a JSON string} → ExtractionResult (no writes)
POST   /configs/suggest           {source_type, source_path} → {draft, json_schema, suggestions[], unmapped[], sampled, scanned, found}:
                                    a draft config for an Obsidian or Word folder, with the evidence for each guess (no writes; #153, ADR-0046)
POST   /configs/correct/table     {source_path, data, document, table | req_id} → one table's cells and those the draft reads from (ADR-0046)
POST   /configs/correct           {source_path, data, document, table, id_cell?, text_cell?, prefixes} → {data, layout_id, separate, reads, changes, other_prefixes}: nothing is written
POST   /configs/id-pattern        {data, layout_id, examples[]} → {id_pattern, id_format, id_flags, examples[{example, before, after}]}: a layout's ID settings for those IDs
POST   /configs/id-pattern/check  {data, layout_id, pattern} → {ok}: 422 if a run couldn't use this hand-typed pattern
POST   /configs/preview           multipart {source_type, data, source_path, document?} → ExtractionResult: an unsaved new config
                                    (a suggested draft) against the user's folder (no writes)
GET    /configs/{id}/samples      → {source_type, fixtures, accepts_upload}

GET    /graph/subgraph            ?center_id&depth&types[] → {nodes[], relationships[]} shaped for the graph canvas
GET    /graph/overview            ?limit= → {nodes[], relationships[], truncated, total_nodes}: the most-connected nodes (cap: KNOTLORE_GRAPH_OVERVIEW_NODES, default 500) and the edges among them (#142)
GET    /graph/search              ?q= → node hits (to jump to a node's neighborhood on the canvas)
GET    /graph/documents           ?doc_id=&doc_id= → what each document has in the graph: its requirements, nodes and note type (#211)
GET    /graph/document            ?doc_id= → {nodes[], relationships[], truncated}: one document's nodes and the edges among them (#211)
POST   /graph/relationships       {from_id, to_id, type} → MERGE on (from_id, to_id, type):
                                    creates with origin=curated, or promotes an existing
                                    same-type edge to curated if one already exists (ADR-0011) (logs §6.4)
PUT    /graph/relationships/{id}  {type} → retype; origin becomes curated              (logs §6.4)
DELETE /graph/relationships/{id}  → logs §6.4 first (tombstones the edge, ADR-0010), then deletes

GET    /plugins                   → {plugins[], errors[], bind} (ADR-0031, ADR-0039). Each plugin: id, label,
                                    description, tier (core | maintained | example; null = third-party),
                                    kind (local | unmanaged | external), status, enabled, port + mcp_path
                                    (local) or url (unmanaged/external), connect_headers (ADR-0039), stderr tail when crashed,
                                    missing_credentials. errors[]: {path, message} per rejected manifest;
                                    bind: KNOTLORE_BIND, for the UI's "teammates can't reach this" warning
GET    /plugins/{id}              → one plugin as above, plus its credential fields: non-secret values,
                                    and only is_set for secrets
POST   /plugins                   {id, label, url, description?, health_url?} → register an external
                                    server by URL (409 on a taken id); local plugins come only from
                                    plugin.yml files on disk, never from the API
DELETE /plugins/{id}              → registered external plugins only
POST   /plugins/{id}/start        → local, managed plugins only; 409 while a required credential is unset
POST   /plugins/{id}/stop         → local, managed plugins only
PUT    /plugins/{id}/credentials  {fields} → writes <data dir>/plugins/<id>.env (never committed);
                                    only declared keys; an empty secret keeps its value
```

The `/plugins` block is the v0.1 surface for MCP/plugin status and management; its shapes are fixed by [ADR-0039](adr/0039-plugin-manifest-v1-discovery-lifecycle-credentials-and-external-registration.md). The knowledge MCP's own traceability tools are MCP tools served on its Streamable HTTP endpoint, not REST routes of the backend.

Jobs run in-process via async task + a runner that supports progress reporting and cancellation. No external queue (no Celery/Redis) — single-user/small-team tool; SQLite job store is enough.

The built frontend is served by the FastAPI backend, so the product deploys as one service ([ADR-0033](adr/0033-frontend-adrs-apply-product-wide-generated-api-client.md)); its TypeScript client is generated from this API's OpenAPI schema.

Relationship creation validates `type` against `kg-schema` and rejects unknown types. `GET /graph/subgraph` enforces a node cap (default 300) and returns a `truncated` flag when hit.

The `/graph` shapes: a node is `{id, type, name, origin, rule_id, source_doc, properties}`; a relationship is `{id, from_id, to_id, type, origin, rule_id, source_doc, source_label, properties}`, matching the preview's field names (`source_label`, the source document's recorded label or null, is the Graph API's own, #119), with `orphaned` among its properties. `depth` is 1 to 5 (default 1) and `types` (repeatable) limits the neighbours to those entity types. `POST` answers `{relationship, created}`, where `created: false` means an existing edge was promoted. `PUT` answers the relationship, which has a new `id` when its type changed. `DELETE` answers 204. An unreachable Neo4j is a 503.

The `/graph` shapes: a node is `{id, type, name, origin, rule_id, source_doc, properties}`; a relationship is `{id, from_id, to_id, type, origin, rule_id, source_doc, source_label, properties}`, matching the preview's field names (`source_label`, the source document's recorded label or null, is the Graph API's own, #119), with `orphaned` among its properties. `depth` is 1 to 5 (default 1) and `types` (repeatable) limits the neighbours to those entity types. `POST` answers `{relationship, created}`, where `created: false` means an existing edge was promoted. `PUT` answers the relationship, which has a new `id` when its type changed. `DELETE` answers 204. An unreachable Neo4j is a 503.

---

## 9. Frontend pages

ADRs 0013–0017 and 0023–0026 govern the whole UI, including pages that came from NAA; NAA's UI is not ported (ADR-0033). [ADR-0047](adr/0047-responsive-workspace-navigation.md) puts Home, Graph, Rules, Sources and Plugins in a shared rail that moves to the bottom on phones. The header includes workspace search, theme and Add source.

**v0.1 pages** (ADR-0034): Landing, Ingest (with Instances), Rules, Instances, MCP/Plugins. The Graph page (correction canvas) came **after v0.1**.

### Landing
Home (`/`) sits inside the shared shell (ADR-0047). Its Thread artwork supports pause and reduced motion. **Explore graph** opens Graph. In a populated workspace with only bundled sample sources, the label is **Explore sample**. An empty graph offers **Add source**. Up to three links on the knot open real node neighbourhoods. **Connect assistant** opens Plugins and **View all sources** opens Sources.

The Azure DevOps, Word documents and Obsidian vault cards open the wizard with their source type and the graph sink pre-filled (`/ingest?source_type=…&sinks=neo4j`). The header's Add source action keeps the route without prefill. See [ADR-0023](adr/0023-landing-page-outside-shell.md) for the Home decisions.

### Ingest
Instance picker first (ADR-0026): choose an existing instance (pre-fills source type, path, sink, and config from its last run) or "New instance" + a name field (auto-named from path if left blank, ADR-0025). Each doc folder, vault or Azure DevOps project is an Instance. Then: source type picker (Obsidian / docx folder / Azure DevOps Server) → path input (for Azure DevOps: collection + project, optional area-path/WIQL filter) → sink checkboxes (graph; vector after v0.1) → config → Run. The config step (#152, ADR-0042 as amended) lists the source type's configs as cards once source, sinks and path are in (title, rule count, when an Instance last used it) and previews the selected one against the user's folder (`POST /configs/{id}/preview` with `source_path`, a dry run: counts by entity type across the folder and a few nodes from a chosen document, or the run's missing/empty-folder message). **Edit rules** opens the Rules editor in a side panel over the wizard; saving closes it with the config still selected and refreshes the preview, and closing with unsaved edits asks first. With no config for the source type, the main action for an Obsidian or Word folder is **Suggest rules from my folder** (#153, ADR-0046): a draft config read deterministically from a sample of the folder, named "<Instance name> rules (suggested)", opens unsaved in the same panel with a preview against the folder. Beside the editor it lists each guess with its evidence: confident ones are in the draft, uncertain ones are unticked until the user adds them, and folders, phrases or headings that match no schema type are listed as such, never made into types. Nothing is saved until Save, through `POST /configs`. "Start from the default rules for this source" (also the only way for Azure DevOps) creates one from the type's template, named after the Instance, and opens it in the panel. When configs exist, **Suggest from this folder** is a secondary action beside the cards. Accepts pre-filled source/sink values when arriving from a Landing card, landing on "New instance." Live progress (poll `GET /jobs/{id}`; SSE is explicitly avoided — it has caused problems in our corporate proxy environment). Results table per doc: skipped / updated / failed / orphan warnings, with error detail expandable. The run's own warnings are listed above the table.

### Rules
Graph-primary (ADR-0024, amended by ADR-0042). A toolbar holds the config picker, the sample selector (a fixture from `GET /configs/{id}/samples`, or an upload for docx and Obsidian), "Preview" and "Save". The rules are on the left (#155): for a new config (from the default rules, a suggestion, or **Start over**), guided questions, one essential setting per screen with help, an example, a progress bar and Back/Next; otherwise a readable summary, sentences saying what Knotlore will do and then "It will also…" for the other settings ("Using the default" until changed). Every value is a chip that opens its schema-generated form in a slide-over over the graph; rules read as sentences, with a plain reading of each pattern. All wording comes from the backend's config schemas, so no raw setting name is shown. Errors show inline, mark their chip and block Save, and a rule's `id` is read-only. The main area is a read-only Cytoscape.js graph of the preview's output, edges styled by origin per ADR-0017; endpoints the sample didn't produce show as stub nodes. Clicking a node or edge opens a panel with its properties. "View as table" opens a bottom drawer of the extracted entities and relationships with the `rule_id` that produced each. One "Preview" click updates both and previews the unsaved edits — no per-keystroke live update, no merge with existing Neo4j graph state. Save writes YAML. **Suggest from a folder** (#153, ADR-0046) asks for a source type and a folder and opens the suggested draft in the side panel the Ingest wizard uses.

### Graph *(after v0.1)*
A Cytoscape.js canvas (ADR-0042) filling the page under the nav, with a search box over its top-left. The page opens on the overview: `GET /graph/overview` draws the most-connected nodes up to the server's cap (default 500), and a notice says "Showing the N most-connected of M nodes. Search to find others." when it left some out. Search box → pick a node → the canvas draws that node's `GET /graph/subgraph`; "Show overview" beside the search box returns to the overview (#142). An empty graph shows an empty state.
- Click selects a node; Ctrl/Cmd-click selects more than one.
- With exactly two nodes selected in order: "Create relationship" → type dropdown (kg-schema's types, from the generated API schema) → `POST /graph/relationships`; the canvas updates without a refetch.
- Select an edge: a side panel shows `origin`, `rule_id` and `source_doc` (as the document's `source_label` where one is recorded), with Retype and Delete actions, each reflected at once. Delete asks first (ADR-0016).
- Edges are styled per ADR-0017, `orphaned: true` in the warning color. Node colors and the legend follow the entity types on the canvas.
- Expand, create, retype and delete work the same on the overview as on a search result.
- Expanding a node merges its neighbors into the view (a second `subgraph` call centered on it) without moving what's drawn.

No node creation, no node property editing, no bulk operations in v1. Requirement ↔ issue links are a property joined at query time (§5), so the canvas doesn't draw them until it gains display-only derived edges, and they can't be curated (ADR-0036).

### Instances
The Sources destination (ADR-0026, amended by ADR-0047). List view (`/instances`): name, source type + path, sink(s), config in use, most recent run's status + timestamp, job count — sorted most-recently-run first. Row click → detail view (`/instances/{id}`). A Word or Obsidian source opens on **Documents** (#211): each document's state, its warning or error, its requirement count (a note's type), when it was last read and "Open in graph", searched by name, filtered to warnings and failures, 50 to a page; a line above says when the latest run is running, failed or cancelled. Its **Runs** tab (`?tab=runs`), and the whole page for other types, has the full job history (`GET /jobs?instance_id=`, each run with its run warnings), rename, "Run again" (navigates to Ingest pre-filled from the instance's last run), delete (catalog-only, ADR-0025).

### MCP/Plugins
The Plugins destination (ADR-0033, amended by ADR-0047). Lists every plugin from its manifest (`GET /plugins`): label, **support tier** (core / maintained / example), local or external, status/health, and the connection details users need to configure their AI assistant. Start/stop for local plugins, credential entry, and registering an external server by URL; external servers show as **third-party** (ADR-0039). v0.1 tiers (ADR-0035): **core** — the knowledge MCP; **maintained** — Azure DevOps; **example** — Jira, Git, Jenkins, Oracle.

---

## 10. Build phases and acceptance criteria

Each phase has a gate; a phase is done only when its gate passes. Phases 1–6 were the original Loom plan, built in order except that Phase 6 landed before Phases 3–5 finished. The v0.1 release (ADR-0034) needs Phases 1–3 and 7–10; **Phases 4 and 5 move to after v0.1**. Within the v0.1 phases, follow the issue dependencies (#31 needs the 1.2.0 schema; #33 needs #32; #35 needs everything else).

### Phase 1 — Pipeline core via CLI (no API, no UI)
Lift NAA extraction into the adapter architecture. `cli.py` runs: `python cli.py ingest --source obsidian --path ./fixtures/vault --sink neo4j --config default.yml`.

**Gate:**
- Fixture vault and fixture docx set ingest successfully into a local Neo4j.
- Obsidian wikilinks appear as `origin: explicit` edges; inferred edges as `origin: extracted` with a `rule_id`.
- Re-running with no changes reports all docs skipped and performs zero graph writes.
- Modifying one fixture doc and re-running updates only that doc's extracted elements.
- A manually inserted `origin: curated` edge survives the re-run (§6.2), and deleting its endpoint's source content flags it orphaned (§6.3).
- **Golden-fixture parity check:** run NAA's current parser and Loom's ported adapter against the same fixture vault/docx and assert the extracted nodes/edges match — proves the port preserved NAA's behavior. Replaces the original F1-benchmark language, which assumed LLM-based extraction; see [ADR-0007](adr/0007-golden-fixture-parity-gate.md).

### Phase 2 — Job runner + FastAPI (jobs, configs, preview)
**Gate:** a job started via `POST /jobs` is observable through completion via polling; cancel works mid-run; `preview` returns the identical extraction a real run would produce for the same doc+config (assert by comparison in a test); invalid config rejected with schema errors.

### Phase 3 — Rules page
**Gate:** a user can open a config, change a rule, preview against a fixture, see the diff in extracted output in both the graph and its table drawer (ADR-0024, ADR-0042), and save — without touching a YAML file by hand. The saved YAML round-trips (load → form → save) byte-stably apart from formatting.

### Phase 4 — Graph page *(after v0.1)*
**Gate:** search → render subgraph → create a typed relationship between two selected nodes → it persists in Neo4j with `origin: curated` → a subsequent re-ingestion of the underlying docs leaves it intact. Delete and retype work and are recorded in `corrections`; a deleted edge stays deleted across a subsequent re-ingestion of its source doc (tombstoning, ADR-0010), not silently recreated. Creating a relationship over an already-existing same-type edge promotes it to curated rather than duplicating it (ADR-0011). Edge styling reflects `origin`.

### Phase 5 — Vector sink *(after v0.1)*
**Gate:** adding ChromaDB touches only `pipeline/sinks/vector.py` + registration + UI checkbox. If it requires edits to `core.py` or source adapters, stop and fix the abstraction instead. "Both" sinks in one job produces graph + vector output from a single extraction pass. The vector sink chunks each document's raw text independently of the entity-extraction rule engine and embeds those chunks (ADR-0012); chunking parameters live in sink-specific config, not the rule YAML (§7).

### Phase 6 — LLM-based prose extraction (opt-in, docx only)
**Gate:** a rule file with `context.prose_extraction.enabled: true` and a `target_entity_types`/`target_relationship_types` subset, run against a fixture docx with prose sections, produces `origin: extracted` entities/relationships tagged with the `prose_extraction` block's stable `id` as `rule_id` — merged into the same `ExtractionResult` as that document's regex-derived output, without disturbing it. Re-running with an unchanged document, model, and `prompt_version` skips prose re-extraction (§6.1 semantics); bumping either the model or `prompt_version` forces re-extraction via `delete_non_curated_for_doc` + rewrite (ADR-0020), leaving curated edges untouched (§6.2) and tombstones honored (§6.4). Ollama being unreachable mid-run degrades that document to partial success — regex output still writes, a warning surfaces, the job continues (ADR-0022) — rather than failing the document or the job. The recall-oriented fixture gate (ADR-0021) passes: all "must contain" items from the curated prose fixture appear in output.

### Phase 7 — Azure DevOps Server source adapter (#31)
**Gate:** run through the real adapter in fixture mode (an injected `httpx` transport serving recorded, synthetic REST responses — no live server), an instance produces one `ISSUE` document per work item and one `COMMIT` document per changeset. Changeset associations become `REFERENCES` edges and changed files become `CHANGES` edges; attached diffs matching the glob become `CHANGES` edges from the issue; every link carries its `via`, and changeset and diff links to the same file are both kept (§6.8). TFVC, diff and checkout paths for the same file land on one `SOURCE_FILE` node via the prefix mappings. `requirement_ids` holds the IDs the work item's text fields cite. Re-ingesting work item B leaves work item A's links into a shared file intact, and an unlinked `SOURCE_FILE` is collected (§6.7). An unchanged re-run skips every document; a work item leaving the query is cleaned up like a removed document. PAT and username/password both authenticate.

### Phase 8 — Knowledge MCP server (#32)
**Gate:** the knowledge MCP moves in from NAA as a separate process on Streamable HTTP, reading the graph against `kg-schema` and importing no pipeline code. Its traceability tools answer "which requirements does this file touch", "where is requirement X specified" and "which issues/commits changed it" by joining `requirement_ids` to `REQUIREMENT.req_id` at query time, returning the union of link sources with each link's `via`. Tests run against fixtures, without a live Azure DevOps Server.

### Phase 9 — MCP plugin manifest v1 + MCP/Plugins page (#33)
**Gate:** the manifest has a versioned JSON Schema and invalid manifests are rejected with a clear error; external servers can be registered by URL only; the UI shows each plugin's support tier and status; credentials are written to the plugin's own env file and never committed.

### Phase 10 — Quickstart, frontend CI and rename (#34, #35, #36)
**Gate (the v0.1 release criterion, ADR-0034):** from a fresh clone, `docker compose up` brings up **one** Neo4j, the backend serving the built UI, and the knowledge MCP, all bound to `127.0.0.1` by default (ADR-0032), and gives a working traceability answer from the bundled **synthetic sample project** — an Obsidian vault, a docx spec with requirement tables, and recorded Azure DevOps REST fixtures with work items, attached `.diff` files and associated TFVC changesets (ADR-0035) — **in under 5 minutes**. CI has a frontend job (generate client → typecheck → lint → build) and a stale generated client fails it. The README and package names say Knotlore and state plainly: no authentication — run only on a trusted network.

---

## 11. Testing expectations

- Unit tests for: hash-skip logic, curated-immunity, orphan detection, rule engine application, schema validation of configs.
- Integration test per phase gate, runnable against a disposable Neo4j (docker-compose file included in repo).
- Fixtures: a mini Obsidian vault (≥ 8 notes with wikilinks, at least one note that links to a non-existent note) and ≥ 3 docx files (one plain prose, one with tables, one that intentionally triggers zero extractions).
- Phase 6 only: a recall-oriented (subset-assertion, not exact-match) fixture for the LLM prose-extraction path — see [ADR-0021](adr/0021-recall-oriented-test-gate-for-llm-extraction.md). Requires a local Ollama instance in CI/dev, distinct from the disposable-Neo4j requirement above.
- Azure DevOps adapter and knowledge MCP (Phases 7–8): tests against **synthetic recorded REST fixtures** through the fixture-mode `httpx` transport. The golden-fixture parity gate (ADR-0007) doesn't apply to them. Those fixtures double as the quickstart's sample project; no test or quickstart step needs a live Azure DevOps Server (ADR-0035).
- Every fixture is synthetic and contains no employer data (ADR-0027).

## 12. Explicitly deferred (recorded so they are not re-litigated)

**After v0.1** (ADR-0034, ADR-0035): graph correction canvas (Phase 4) · vector sink / ChromaDB (Phase 5) · git history source adapter (reuses the `COMMIT` type unchanged; picks up `AB#123`-style links if the team adopts them) · Jira Data Center/Server and GitHub/GitLab issue adapters · authentication (per-user tokens, then OAuth — revisit on the first untrusted network, ADR-0032) · a formal ingestion plugin contract · Settings page · display-only derived requirement ↔ issue edges in the canvas, and curating them (ADR-0036).

**Deferred indefinitely:** xlsx/pptx source adapters · node CRUD in canvas · correction-rate analytics UI · visual rule builder (editing rules by manipulating a graph directly — distinct from the read-only preview graph reopened by ADR-0024) · SharePoint · multi-tenancy · full-reingest UI · per-instance graph partitioning (tagging nodes/edges with `instance_id` — the Instances page, ADR-0025, is catalog-only and doesn't need this).

**Not deferred — ruled out:** a code graph (ADR-0029) · a general-purpose MCP hub (ADR-0028) · LLM-based extraction in the core path (ADR-0027).

## 13. Open items requiring human input before Phase 1

Items 1–4 were resolved by grilling against the actual NAA source (`D:\Cloned Projects\NAA`) — see §1, §5, §7, and `docs/adr/0001`–`0007`.

1. ~~Paths to NAA source~~ — resolved, see §1.
2. ~~Example of the current NAA YAML parsing config~~ — resolved: `NAA/parsing-rules/br_requirements.yml`, see §7.
3. ~~Location of the extraction validation dataset~~ — moot: no such dataset or LLM-benchmark harness exists in NAA; replaced by the golden-fixture parity gate (ADR-0007).
4. ~~Confirmation of Obsidian mappings~~ — resolved: note→type and wikilink→relationship mappings are real code (`NAA/pipeline/src/config.py`), now moving into per-config YAML (ADR-0004) rather than staying fixed.
5. Neo4j and ChromaDB connection details for local dev (put in `.env`, never in code) — still open; an operational/setup task, not a design decision.
