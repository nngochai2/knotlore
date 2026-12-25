# 0040 — Quickstart: compose layout, sample seed on first start, and the timed CI gate

## Status
Accepted (2026-12-05). Implements #35. Narrows ADR-0034's sample-project list; builds on ADR-0032, ADR-0033 and ADR-0039.

## Context
ADR-0034 makes the v0.1 release criterion "from a fresh clone, `docker compose up` gives a working traceability answer from the bundled sample project in under 5 minutes". Before #35:

- `docker-compose.yml` ran Neo4j and Ollama only, published on every interface, with a hard-coded password;
- the backend had no image, served its API at the root (`/jobs`, `/instances`, ...), and relied on the Vite dev proxy to strip the frontend's `/api` prefix;
- the knowledge MCP had an image but no compose service;
- the sample project existed only as test fixtures, listed twice by hand.

Resolved in a `/grilling` session on 2026-12-05.

## Decision

**Compose layout.** The default stack is three services:

| Service | Image | Published port |
|---|---|---|
| `neo4j` | `neo4j:5-community`, with a healthcheck | 7474 (browser), 7687 (bolt) |
| `backend` | `backend/Dockerfile`, built from the repo root | 8000 (API + UI) |
| `knowledge-mcp` | `knowledge-mcp/Dockerfile`, built from the repo root | 8765 (`/mcp`) |

- Every published port is `"${KNOTLORE_BIND:-127.0.0.1}:<port>:<port>"`. Inside the containers, services bind `0.0.0.0`. So ADR-0032's one documented setting, `KNOTLORE_BIND=0.0.0.0`, also exposes the Docker stack.
- The backend and the knowledge MCP wait for `neo4j` with `depends_on: condition: service_healthy`. The backend gets its own `GET /api/health`, which the image's `HEALTHCHECK` polls; the knowledge MCP's compose healthcheck polls its `/health`.
- **Ollama** moves behind the `llm` profile (`docker compose --profile llm up`). Prose extraction is opt-in, and pulling the image would break the 5-minute budget on its own.
- **Neo4j password:** `NEO4J_AUTH=neo4j/${NEO4J_PASSWORD:-knotlore-local}`. The backend and the knowledge MCP read the same variable. A fixed default is acceptable because Neo4j is published on loopback only. The README says to change it before setting `KNOTLORE_BIND`.
- **State:** one `knotlore-data` volume at `/data` holds the SQLite store, the configs and the plugin credentials (`KNOTLORE_DATA_DIR`). Neo4j keeps its own volume. `docker compose down -v` is the documented reset.
- **Images are built from source in v0.1.** Prebuilt GHCR images come in a follow-up only if the timed run exceeds the budget.

**Backend image.** This is a multi-stage build. A `node` stage runs `npm ci && npm run build`. The `python:3.11-slim` stage `pip`-installs the backend's dependencies and runs the backend from source in the repo's own layout under `/app`, because plugin discovery and `kg-schema` are found relative to the repo root. It copies in `kg-schema/`, the built frontend, the sample project and the plugin manifests. It runs as a non-root user.

**API under `/api`; the UI from `/`.** Every API router is mounted under `/api`, and the Vite proxy no longer rewrites the path. When `KNOTLORE_STATIC_DIR` is set, the backend serves that directory from `/` and falls back to `index.html` for any other non-API path, so client-side routes such as `/instances` survive a reload. Dev and tests leave it unset. This is ADR-0033's "one service".

**Plugins in Docker.** The backend container sets `KNOTLORE_PLUGIN_KNOWLEDGE_URL=http://knowledge-mcp:8765`, which makes the core plugin unmanaged (ADR-0039). The image still carries every manifest, so the MCP/Plugins page lists the Azure DevOps plugin. Local plugins can't start in the image, which has no `uv` or plugin runtimes. The start error says so, and so does the README.

**Sample project.** The sample is:
- the Obsidian vault;
- one docx spec (`Billing spec.docx`, matched by work item 101's attachment);
- the recorded Azure DevOps fixtures, which run through the real adapter in fixture mode.

That replaces ADR-0034's "small git repo + issue fixtures": ADR-0035 already made Azure DevOps (TFVC changesets and attached diffs) the v0.1 tracker. The files stay in `backend/tests/fixtures/`, and the image copies them to `/app/sample`.

**One definition, two users.** `app/sample.py` lists the sample's sources, each with a source type, a path and a config, relative to a sample root. `test_seed_graph.py` and the seed hook both use it, so the sample doubles as the end-to-end fixture by construction.

**Seed on first start.** With `KNOTLORE_SEED_SAMPLE=1`, which only compose sets, the backend's startup checks the Instance catalog. If it's empty, the backend creates one Instance per sample source and starts one job for each through `JobRunner`. If any Instance exists, it does nothing, so a restart doesn't reseed. A user who deletes every Instance gets the sample back on the next start; unsetting the flag stops that. The seeded Instances and jobs show up in the UI like any others.

**Timed acceptance gate.** `scripts/quickstart_check.py` (run with `uv run`):
1. polls `GET /api/jobs` until the seeded jobs finish, and fails on any failure;
2. connects to `http://127.0.0.1:8765/mcp` with the MCP Python SDK;
3. calls `trace_requirement("BR01")`;
4. asserts that the answer contains `Billing spec.docx`, a work item, a changeset and a file.

A `quickstart` CI job, run on every PR and every push to `main`, times `docker compose build --no-cache`, `docker compose up -d` and the check, and fails above 300 seconds.

## Consequences
- The frontend's `/api` prefix is now real. Backend tests and every other API client use `/api/...` paths. The generated client (#34) targets the same prefix.
- CI gets slower by one cold image build per run, which is the price of enforcing the release criterion rather than asserting it.
- A host that's slower than a GitHub runner may need longer than 5 minutes on its first run. The CI number is the reference.
- Running with `KNOTLORE_BIND=0.0.0.0` and the default Neo4j password exposes a database anyone on the network can log in to. The README warns about this next to the setting.

## Amendment (2026-12-25, #139)
The backend also mounts one host folder, `${KNOTLORE_SOURCES:-./sources}`, read-only at `/sources`, so users can ingest their own folders. `./sources` is committed empty (its `.gitignore` ignores everything else), so the quickstart and its CI job need no change. The compose file passes `KNOTLORE_SOURCES_DIR` and `KNOTLORE_SOURCES_HOST` to the backend, which reports them at `GET /api/runtime` and names them in missing-folder and empty-folder errors.
