# Knotlore

**Give your AI assistant the requirements and history your code doesn't contain.**

Knotlore is for teams maintaining long-lived systems whose real requirements live in documents (Word specs, wikis, Obsidian vaults) and in an issue tracker, not in the code. It ingests them into a self-hosted Neo4j knowledge graph with **deterministic, rule-driven extraction** and serves that graph to AI coding assistants over MCP. An assistant can then answer questions like:

> *Which requirements does this file touch, where are they specified, and which work items changed them?*

> **Status: v0.1.4.** Document and Obsidian ingestion, the job API, the Add source, Sources and Rules pages (with rules suggested from your own folder), the Graph page for correcting relationships, the Azure DevOps Server adapter, the knowledge MCP server and the one-command quickstart all work. The Azure DevOps adapter's live mode has so far been tested against a faked transport, not a real server. The project was renamed from its working name, `loom`, which the code still uses in places.

## Quickstart

Requires Docker, and nothing else.

> **No authentication: run Knotlore only on a trusted network.** The quickstart publishes every port on `127.0.0.1` only; see the [security model](#security-model) before changing that.

```bash
git clone https://github.com/nngochai2/knotlore.git
cd knotlore
docker compose up
```

The first start builds the images, starts Neo4j, the backend (API and UI) and the knowledge MCP, and ingests a synthetic **sample project**: an Obsidian vault, a Word spec with requirement tables, and recorded Azure DevOps work items with their TFVC changesets and attached diffs. It takes a few minutes; CI checks that it stays under five.

- **UI:** http://127.0.0.1:8000 opens on the landing page. The Sources page shows the three sample sources and their ingestion runs; if an Obsidian or Word folder moves, use **Change folder** on that source's page. The Rules page walks a new config through plain-language questions, then shows a readable summary to review and edit; for an Obsidian or Word folder, **Suggest from a folder** drafts the rules from what it finds, with the evidence for each. The Graph page opens on the whole graph (the most-connected nodes, on a large one) and can hide relationship names; search for a node to see its neighbours, select a relationship to see which document it came from, and add, retype or delete relationships.
- **MCP:** `http://127.0.0.1:8765/mcp` (Streamable HTTP). Add it to your AI assistant, for example in Claude Code:

  ```bash
  claude mcp add --transport http knowledge http://127.0.0.1:8765/mcp
  ```

  The MCP / Plugins page shows the same URL and config snippets for other clients.
- **Ask:** *"Where is requirement BR01 specified, and which work items, changesets and files are linked to it?"* The assistant answers with `trace_requirement`: the spec, work item 101, changeset 2001 and the three files it changed, each link with its provenance.

To check the whole path from the command line, run `uv run scripts/quickstart_check.py`.

**Your own folders.** The backend container can't see your disk, only one folder of it: `KNOTLORE_SOURCES` (default `./sources`, next to `docker-compose.yml`), mounted read-only at `/sources`. Put a vault or a folder of `.docx` specs under it and enter it on the Add source page as `/sources/<name>`, for example `./sources/MyVault` as `/sources/MyVault`. To use a folder elsewhere, point `KNOTLORE_SOURCES` at its parent (`KNOTLORE_SOURCES=/home/you/Notes`, or `C:\Users\you\Notes` on Windows) and run `docker compose up -d` to recreate the backend. If a run finds no documents in a folder whose source has some, it fails and removes nothing, since an empty folder is often one that isn't mounted; if the folder really is empty now, confirm it on the Add source page (or pass `--allow-empty-source` to `cli.py ingest`).

**Settings** (shell or a `.env` file next to `docker-compose.yml`):

| Variable | Default | |
|---|---|---|
| `KNOTLORE_BIND` | `127.0.0.1` | Host address every port is published on. `0.0.0.0` exposes the stack to your network; see the security model below. |
| `KNOTLORE_GRAPH_OVERVIEW_NODES` | `500` | The most nodes the Graph page draws when it opens: the most-connected ones, with a notice when the graph has more. Search reaches the rest. |
| `KNOTLORE_SOURCES` | `./sources` | The host folder the backend sees, read-only, at `/sources`. Enter folders under it as `/sources/<name>`. |
| `NEO4J_PASSWORD` | `knotlore-local` | Neo4j's password, shared by the backend and the MCP. **Change it before exposing the stack.** |

**Uploaded documents.** A source can also hold Word files uploaded from the browser instead of read from a folder; see [Running it for a team](#running-it-for-a-team).

**Previews** of a Word folder keep what they read for the next one, up to `KNOTLORE_PREVIEW_CACHE_MB` (150) of document text and tables; the process can grow by about twice that. A changed file is read again, and runs keep nothing.

**Reset** to a fresh sample: `docker compose down -v`, which deletes the graph and Knotlore's data volume, uploaded documents included.

**Back up and restore**, and splitting ids that folders share: see [Back up, restore and split-ids in Docker](docs/backup-and-split-ids.md).

**Upgrading from a pre-rename build:** the job database is now `knotlore.sqlite3` (it was `loom.sqlite3`), and the `LOOM_DB_PATH`, `LOOM_CONFIGS_DIR` and `LOOM_FIXTURES_DIR` settings are now `KNOTLORE_*`. To keep earlier sources and job history, rename the file before the new version first starts. In Docker: `docker compose down` (without `-v`, which would delete the volume), `docker compose build`, `docker compose run --rm --no-deps backend mv /data/loom.sqlite3 /data/knotlore.sqlite3`, then `docker compose up -d`. Without Docker, stop the backend and rename `backend/loom.sqlite3` to `backend/knotlore.sqlite3`. Otherwise Knotlore starts with a fresh database and seeds the sample project again.

**Local plugins** such as Azure DevOps are listed on the MCP / Plugins page, but they can't run inside the Docker image, which has no plugin runtimes. To use them, run Knotlore outside Docker (see [Getting started (development)](#getting-started-development)).

**Prose extraction** needs a local LLM: `docker compose --profile llm up` also starts Ollama. It's off by default because its image alone would take longer than the rest of the quickstart.

## Running it for a team

Knotlore can run on one machine that everyone on a trusted network opens in a browser. **There is no login:** anyone who can reach it can add, change and delete sources and their files. Read the [security model](#security-model) first.

1. **Before the first start**, make a `.env` file next to `docker-compose.yml`:

   ```bash
   KNOTLORE_BIND=0.0.0.0
   NEO4J_PASSWORD=<a long password of your own>
   ```

2. Start it with `docker compose up -d`, and let the machine's firewall admit ports 8000 (the app), 8765 (the assistants' MCP) and, only if people use Neo4j's own browser, 7474 and 7687.
3. On another machine, open `http://<the server's name or address>:8000`.
4. Choose **Add source**, then **Word documents**. At step 3, keep **Upload files** and drop your `.docx` files in.
5. Click **Suggest rules from these files**, check what they read and what looks missed, and click **Save and use**.
6. Click **Run**. Files added later on the source's page are read straight away with the same rules.

**Already started with the default password?** Neo4j takes `NEO4J_PASSWORD` only when its volume is new. Change the password in Neo4j first, then put the same one in `.env` and run `docker compose up -d`:

```bash
docker compose exec neo4j cypher-shell -u neo4j -p knotlore-local -d system \
  "ALTER CURRENT USER SET PASSWORD FROM 'knotlore-local' TO '<your password>'"
```

**Who can do what.** Everyone can do everything on the pages: upload, replace, remove and restore files, edit rules, run and delete sources. The page keeps a history of uploads and removals, without names; the server's log of them holds the addresses.

**Where the files are.** In Knotlore's data volume:

| | Path | Kept |
|---|---|---|
| A source's files | `/data/uploads/<source id>/` | While the source is |
| Removed and replaced files, under ids rather than names | `/data/uploads-removed/` | 30 days |
| A deleted source's folder | `/data/uploads-removed/sources/<source id>/` | 30 days |

Removed and replaced files can be restored on the source's page. A deleted source's can't; whoever runs the server can copy them out with `docker compose cp backend:/data/uploads-removed/sources/<source id> .`

A source made with **Add source** and never run is deleted after 30 days with nothing done to it. The page says the date beforehand.

**Back up** both volumes together, uploaded files included: see [Back up and restore](docs/backup-and-split-ids.md). `docker compose down` keeps them. **`docker compose down -v` deletes them**, graph and uploaded files alike.

Folders on the server work as before (see **Your own folders** above), and suit large archives and Obsidian vaults. If you run `cli.py ingest --db` on a source with uploaded files, stop the server first and set `KNOTLORE_DATA_DIR`. The limits are `KNOTLORE_UPLOAD_MAX_FILE_MB` (25), `KNOTLORE_UPLOAD_MAX_FILES` per upload (200, checked by the page), `KNOTLORE_UPLOAD_MAX_TOTAL_MB` (2000, kept files included), `KNOTLORE_UPLOAD_MAX_UNPACKED_MB` (200), `KNOTLORE_UPLOAD_MAX_XML_MB` (50), `KNOTLORE_UPLOAD_MAX_IN_FLIGHT` (8), `KNOTLORE_UPLOAD_KEEP_DAYS` (30), `KNOTLORE_UPLOAD_UNRUN_DAYS` (30) and `KNOTLORE_UPLOAD_LOG_DAYS` (90).

## How it works

```
[SourceAdapter] → [Extraction] → [RuleEngine] → [SinkAdapter(s)] → Neo4j ← knowledge MCP ← your AI assistant
```

- **Sources.** Obsidian vaults and `.docx` specs today. **Azure DevOps Server** (on-prem): work items, associated TFVC changesets and attached `.diff` files, linked to the files they change and the requirements they cite.
- **Deterministic extraction.** YAML rule files (regex over document tables and text, edited through a form with live preview) map content onto a fixed, versioned schema, [`kg-schema`](kg-schema/schema.json). No LLM in the core path. An opt-in, local-only (Ollama) LLM pass exists for prose sections.
- **Provenance on everything.** Every node and edge records its `origin` (`extracted` / `explicit` / `curated`), source document, content hash, the rule that produced it and the schema version. Traceability links also record where they came from (`via: changeset 123`, `via: attachment fix.diff`).
- **Incremental and safe to re-run.** A run skips documents whose content and rules are both unchanged since the last one. The others are read again, removed ones are cleaned up, and an Obsidian note that appears, moves or comes back gets its incoming links. Folders added from v0.1.2 on have ids of their own, so two with the same layout don't overwrite each other, and one folder written two ways (`/docs/vault/` and `/docs/vault`) is one source, not two. Human corrections (`curated`) always survive re-ingestion, and edges left dangling by a re-ingest are flagged, never silently deleted.
- **Knowledge MCP:** traceability-shaped tools over Streamable HTTP, not raw graph queries.

What Knotlore deliberately is **not**: a document manager, a code graph (your assistant already reads code well), or a general-purpose MCP hub.

## Security model

**No authentication: run Knotlore only on a trusted network.** Every service binds to `127.0.0.1` by default, and the compose file publishes every port on the host's loopback. Exposing Knotlore to a network is an explicit choice: set `KNOTLORE_BIND=0.0.0.0`, and change `NEO4J_PASSWORD` first, since anyone who can reach port 7687 can otherwise log in to the graph with the default password. See [SECURITY.md](SECURITY.md) and [ADR-0032](docs/adr/0032-trusted-network-deployment-localhost-default.md).

## Getting started (development)

To work on Knotlore itself, run the pieces outside Docker. This is also how you run local plugins.

Requires Python 3.11+, [`uv`](https://github.com/astral-sh/uv), Node.js 22+ and Docker.

```bash
# Neo4j only, 5.23 or later (add `--profile llm ollama` for the opt-in prose extraction)
docker compose up -d neo4j

# Backend: the API is served under /api (ADR-0040)
cd backend
uv sync --locked --extra dev   # from the committed uv.lock
cp .env.example .env           # NEO4J_URI / NEO4J_USER / NEO4J_PASSWORD
set -a; . ./.env; set +a       # nothing loads .env for you
export PYTHONPATH=..           # the repo root, for kg-schema
uv run --locked uvicorn app.main:create_app --factory --reload

# Frontend (separate terminal)
cd frontend
npm install
npm run dev
```

Serve the graph to an AI assistant with the knowledge MCP server (Streamable HTTP at `http://127.0.0.1:8765/mcp`):

```bash
cd knowledge-mcp
uv sync --locked
NEO4J_PASSWORD=... uv run --locked python -m knowledge_mcp    # also KNOTLORE_BIND, KNOTLORE_MCP_PORT, NEO4J_URI, NEO4J_USER
```

Its tools are `find`, `trace_requirement`, `trace_file`, `issue_history`, `get_node` and `graph_overview`. Every link in an answer says where it came from (`via`), and links the sources name but the graph can't follow are listed as `unresolved` ([ADR-0038](docs/adr/0038-knowledge-mcp-server-location-tools-provenance-and-test-seam.md)).

The tools answer for Azure DevOps (work items and TFVC changesets) and for Git repositories. A Git commit links to what its message or its merged branch's name cites: requirement IDs, and issue keys, of which `AB#123` resolves to Azure DevOps work item 123 and any other is `unresolved` until its tracker is ingested. `trace_requirement`, `trace_file` and `issue_history` list the newest 50 commits and say how many they left out; ask for more with their `limit` argument.

Or let the backend run it: the **MCP / Plugins** page lists every plugin with its support tier (core, maintained, example, or third-party for servers registered by URL), starts and stops the ones Knotlore runs, stores their credentials outside the repository (`KNOTLORE_DATA_DIR`, default `./data`), and shows the URL and snippets to paste into your AI assistant ([ADR-0039](docs/adr/0039-plugin-manifest-v1-discovery-lifecycle-credentials-and-external-registration.md)). The backend runs local plugins with `uv run`, so `uv` must be on its `PATH`.

Or ingest from the CLI without the API or UI, in `backend/` with the same settings and `PYTHONPATH` as above:

```bash
uv run --locked python cli.py ingest --source obsidian --path ./path/to/vault \
    --sink neo4j --config ./path/to/vault-config.yml --db ./knotlore.sqlite3
uv run --locked python cli.py ingest --source docx --path ./path/to/docs \
    --sink neo4j --config ./path/to/rules.yml --db ./knotlore.sqlite3
```

Folders added by an earlier version that have files at the same relative paths share nodes in the graph. `split-ids` lists them, and gives one of them ids of its own. Run every folder to completion from the app, then stop the server and back up the database and the graph (in Docker, follow [these steps](docs/backup-and-split-ids.md) instead):

```bash
uv run --locked python cli.py split-ids --db ./knotlore.sqlite3                          # list them
uv run --locked python cli.py split-ids --db ./knotlore.sqlite3 --instance <id>          # what would change
uv run --locked python cli.py split-ids --db ./knotlore.sqlite3 --instance <id> --apply
```

Run the checks with `uv run --locked` in front of `mypy app cli.py` and `pytest` in `backend/`, `mypy` and `pytest` in `knowledge-mcp/`, and `mypy` and `pytest` in each `plugins/<id>/`. Tests that need a live Neo4j skip unless `NEO4J_TEST_URI` points at a throwaway one; [CONTRIBUTING.md](CONTRIBUTING.md) has the details.

## Azure DevOps credentials

The Azure DevOps source config never holds a username, password or token ([ADR-0037](docs/adr/0037-azure-devops-adapter-revision-hashes-config-secrets-reference-rebuild.md)). Its **Sign-in** settings take the *names* of environment variables on the backend, such as `ADO_USERNAME` and `ADO_PASSWORD`, and the values live in the backend's environment. Typing the username itself into the form gives an error that says so. The Rules page shows, under each name, whether that variable is set on the server (never its value), once the config is saved.

```yaml
auth:
  username_env: ADO_USERNAME
  password_env: ADO_PASSWORD
  scheme: ntlm        # or basic; for a personal access token use `pat_env: ADO_PAT` instead
```

- **NTLM username:** write it as `DOMAIN\user` or `user@domain`. `DOMAIN/user`, with a forward slash, is not understood by NTLM.
- **Quote the value in `.env`.** A backslash in an unquoted value is dropped when the file is sourced with `set -a; . ./.env`, so `DOMAIN\jane` becomes `DOMAINjane`. Single quotes keep every character as written.

Running locally, in `backend/.env` (then `set -a; . ./.env; set +a` before starting the backend, as above):

```bash
ADO_USERNAME='DOMAIN\jane'
ADO_PASSWORD='the-password'
```

In Docker, put the same lines in `backend.env` next to `docker-compose.yml` (git-ignored; the compose file reads it if it exists), then `docker compose up -d backend` to apply it:

```bash
ADO_USERNAME='DOMAIN\jane'
ADO_PASSWORD='the-password'
```

If the server answers 401, the job fails with "the server rejected the credentials in ADO_USERNAME / ADO_PASSWORD", naming the variables and never their values. The **MCP / Plugins** page's Azure DevOps plugin is separate: its form takes the real values, which it stores outside the repository ([ADR-0039](docs/adr/0039-plugin-manifest-v1-discovery-lifecycle-credentials-and-external-registration.md)).

## Documentation

- [`docs/knotlore-spec.md`](docs/knotlore-spec.md): the full specification, including behavioural invariants, the API surface and build phases.
- [`docs/adr/`](docs/adr/): one file per architectural decision. Start with [ADR-0027](docs/adr/0027-product-positioning-knotlore.md) (positioning) and [ADR-0034](docs/adr/0034-v0-1-release-scope-and-quickstart-criterion.md) (v0.1 scope).
- [`CONTEXT.md`](CONTEXT.md): domain glossary.

## Repository layout

```
backend/      FastAPI app, ingestion pipeline (sources, rules, sinks), job runner, CLI
frontend/     React + Vite + TypeScript UI
knowledge-mcp/ the knowledge MCP server (the core plugin): read-only traceability tools over the graph
plugins/      other MCP plugins, one folder each with a plugin.yml, and the manifest's JSON Schema
kg-schema/    versioned entity/relationship schema, the contract between ingestion and the MCP server
docs/         spec, ADRs, agent workflow conventions
```

## Contributing

Issues and PRs are welcome. Please read [CONTRIBUTING.md](CONTRIBUTING.md) and the [Code of Conduct](CODE_OF_CONDUCT.md) first.

## License

[MIT](LICENSE)
