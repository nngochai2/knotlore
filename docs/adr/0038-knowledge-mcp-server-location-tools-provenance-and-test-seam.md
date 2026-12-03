# 0038 — The knowledge MCP server: location, traceability tools, provenance, and its test seam

## Status
Accepted (2026-12-03). Implements #32. Settles the layout ADR-0028 left open, and the tool and output shape that ADR-0034, ADR-0035 and ADR-0036 describe only by example.

## Context
ADR-0028 moves NAA's knowledge-graph MCP server into this repo as a separate process that reads the graph through `kg-schema` and never imports pipeline code. ADR-0031 makes it Streamable HTTP, ADR-0032 binds it to localhost by default, and ADR-0034 asks for traceability-shaped tools rather than raw graph lookups. ADR-0035/0036/0037 leave several links to be joined at query time: `requirement_ids` → `REQUIREMENT.req_id`, `attachment_names`/`attachment_md5s` → ingested documents, and `parent_id`/`related_ids` → other work items.

NAA's server is SSE-based, partly write-capable (a note staging flow, `assign_br_category`), and shaped around one project's FDD/SDD documents. CI has no Neo4j, so none of the Cypher the sink or a query tool runs has been exercised against a real database.

While designing this, the repo's own fixtures turned out not to join: the docx rule formats requirement IDs as `BR01`, while the Azure DevOps fixture config formats them as `BR-01`.

Resolved in a `/grilling` session on 2026-12-03.

## Decision

**Location and packaging.** The server lives in a top-level `knowledge-mcp/` next to `backend/` and `kg-schema/`, as the package `knowledge_mcp` with its own `pyproject.toml`, virtualenv, `mypy --strict` run and CI job. It loads `kg-schema` with `importlib`, as the backend does. Not `mcp/`: that is the SDK's package name. Future plugin servers (#33) go under `plugins/`.

**Runtime.** The `mcp` Python SDK (`>=1.30,<2`; the tests use its `streamable_http_client`), FastMCP, `streamable-http` transport at `/mcp`, stateless with JSON responses: the tools are read-only request/response calls and need no session or server-sent stream. Settings come from the environment:
- `KNOTLORE_BIND` (default `127.0.0.1`): the one bind setting ADR-0032 calls for, which other services adopt later;
- `KNOTLORE_MCP_PORT` (default `8765`), clear of the backend's `8000`;
- `NEO4J_URI`, `NEO4J_USER`, `NEO4J_PASSWORD`.

`GET /health` returns `200` with the Neo4j status and `kg-schema` version, or `503` when Neo4j is unreachable, for the plugin manifest's health check (#33). The server ships a Dockerfile; wiring it into `docker-compose.yml` is the quickstart's job (#35).

**One driver module, read-only.** `knowledge_mcp/graph.py` is the only module that imports `neo4j` (spec §6.5). It exposes one typed method per query and runs each in a read transaction, so the database itself rejects a write. Tool modules hold no Cypher.

**Nothing written, nothing NAA-specific.** NAA's write tools (note staging, approval and commit; `assign_br_category`) are not ported, and neither are its FDD/SDD-shaped tools (`get_use_cases`, `get_documents`).

**Six tools:**
1. `find(query, types?, limit)`: the entry point. A case-insensitive match on name, requirement id, work item id and path across all entity types, returning short references.
2. `trace_requirement(req_id)`: where the requirement is specified, the issues and commits that cite it, the files they changed, and which attached spec documents match it.
3. `trace_file(path, code_root?)`: the issues and commits that changed a file, and the requirements reached through them.
4. `issue_history(work_item_id, project_url?)`: a work item's fields, parent, children and related items, changesets, the union of files changed, attachments matched to ingested documents, and requirements.
5. `get_node(id)`: one node and its direct edges, for drilling down (vault notes included).
6. `graph_overview()`: counts per type, the schema version, and the projects and code roots present.

**Output and provenance.** Every tool returns structured output (an `outputSchema` and `structuredContent`, with a JSON text fallback). Every link in an answer carries `via: list[str]`:
- a stored edge's `via`, split on `"; "`, so a file reached both through a changeset and an attached diff lists both (ADR-0035);
- for a link joined at query time, a description of the join, such as `requirement_ids of work item 101` or `attachment 'Billing spec.docx' (md5)`.
- for a node reached through another link, the hop that reached it: `trace_requirement` lists a commit that references a citing work item as `references work item 101`, because that edge's own `via` (`changeset 2001`) wouldn't say why the commit is relevant.

Each answer has an `unresolved` section listing requirement IDs with no `REQUIREMENT` node, attachments that match no ingested document, and parent or related ids that aren't in the graph. A missing link is information, as a disagreeing one is.

**Query-time joins:**
- **Requirements:** exact equality on the normalised ID. The docx rule's `id_format` and the Azure DevOps config's `requirement_id.format` must produce the same normal form. A mismatch shows up under `unresolved` rather than being papered over by a loose comparison that would also defeat an index. The fixture config is corrected to `BR{:02d}`.
- **Attachments:** a non-empty `attachment_md5s[i]` is matched against the `content_hash` of docx-derived nodes (the file's MD5), giving `match: "md5"`. Otherwise `attachment_names[i]` is matched against those nodes' `source_file` basename, giving `match: "filename"`. An attachment over the size cap has an empty hash and only tries the filename.
- **Work items:** `parent_id`/`related_ids` are matched against `ISSUE.work_item_id` within the same `project_url`, and children are the issues whose `parent_id` is this item's id.

**Ambiguity is returned, not guessed.** A work item id or path present in more than one project or code root returns every candidate with its `project_url` or `code_root`. A path is matched exactly on the normalised repo-relative path first; failing that, by suffix (`ENDS WITH '/' + path`), flagged `match: "suffix"`.

**Test seam: a committed graph snapshot and a real Neo4j.** CI gains a Neo4j service container.
- A backend test marked `neo4j` ingests the Azure DevOps fixture project, the vault, and one spec document (a copy of the docx table fixture named after work item 101's attachment, `Billing spec.docx`) through the real `Neo4jSink`, then dumps the graph to `knowledge-mcp/tests/seed_graph.json`. The dump leaves out `created_at`/`updated_at`, sorts nodes by id and edges by `(from, type, to)`, and is asserted equal to the committed file, like the golden fixtures, with a regenerate flag.
- The MCP tests load that file into Neo4j with generic Cypher, so they never import backend code. They exercise the tools through the SDK's in-memory client, plus one HTTP smoke test against `/mcp`.
- Neo4j-marked tests skip locally when `NEO4J_TEST_URI` is unset, and fail in CI instead of skipping.

The same backend setup carries the live checks #40 left open: that `SET n.x = null` removes a property, and that the `SOURCE_FILE` clean-up deletes only unlinked nodes.

## Consequences
- The snapshot pins the contract between sink and server. A sink change that alters what the server reads fails the backend's snapshot test first, and regenerating the snapshot then runs the MCP tests against the new shape.
- The seed adds a copy of the docx table fixture named after the fixture work item's spec attachment, so the filename join is exercised. The MD5 join is covered by a dedicated MCP test, because the recorded attachment's bytes are asserted by the adapter's own tests and can't become a real docx.
- Neo4j-backed tests need Docker locally. CI is the gate.
- ADR-0028's suggested `mcp/knowledge/` path is not used.
