# Contributing to Knotlore

Thanks for your interest. Knotlore is maintained by one person in a few hours a week, so the most useful contributions are small, focused, and tied to an existing issue.

## Before you start

- **Open or find an issue first.** Issues are triaged with five labels ([`docs/agents/triage-labels.md`](docs/agents/triage-labels.md)). Issues labelled `ready-for-human` or `ready-for-agent` are ready to pick up. Anything still `needs-triage` may change shape, so comment before you start on one.
- **Read the decisions.** The spec is [`docs/knotlore-spec.md`](docs/knotlore-spec.md), and each architectural decision is an ADR in [`docs/adr/`](docs/adr/). Domain terms are defined in [`CONTEXT.md`](CONTEXT.md). A change that contradicts an accepted ADR needs a new ADR, not just a PR.
- **Scope.** Feature requests are judged against the requirements-traceability use case ([ADR-0027](docs/adr/0027-product-positioning-knotlore.md)). Some things are ruled out on purpose: a code graph (ADR-0029), a general-purpose MCP hub (ADR-0028), and LLM-based extraction in the core path (ADR-0027).

## Development setup

Requires Python 3.11+, [`uv`](https://github.com/astral-sh/uv), Node.js 22+ and Docker.

```bash
# Backend
cd backend
uv sync --locked --extra dev      # from the committed uv.lock
uv run --locked mypy app cli.py   # strict; must stay clean
uv run --locked pytest            # tests marked `neo4j` skip unless NEO4J_TEST_URI is set (see below)

# Knowledge MCP server
cd knowledge-mcp
uv sync --locked --extra dev      # from the committed uv.lock
uv run --locked mypy              # strict; must stay clean
uv run --locked pytest

# Plugins: each one under plugins/ (azure-devops, git, ...)
cd plugins/git
uv sync --locked --extra dev
uv run --locked mypy      # strict
uv run --locked pytest

# Frontend
cd frontend
npm install
npm run typecheck && npm run lint && npm test && npm run build   # tests: Vitest, for src/lib logic and pages rendered to HTML
```

The backend's dependency versions come from `backend/uv.lock`, not the ranges in `pyproject.toml`: FastAPI and Pydantic releases change the exported OpenAPI schema. **After changing a dependency** in `backend/pyproject.toml` or `knowledge-mcp/pyproject.toml`, run `uv lock` in that folder and commit its `uv.lock`. CI and the Docker images install with `--locked`, so they fail if the lock is stale.

**After changing an API route or model**, regenerate the frontend's API client (ADR-0033) and commit both files. CI fails if they're stale:

```bash
cd backend && uv run --locked python scripts/export_openapi.py ../frontend/openapi.json
cd ../frontend && npm run gen:api   # writes src/api/schema.d.ts
```

`docker compose up -d neo4j` starts a local Neo4j for manual end-to-end runs; `docker compose up` runs the whole quickstart stack, and `uv run scripts/quickstart_check.py` checks it end to end (ADR-0040).

Tests marked `neo4j` need a **throwaway** Neo4j, because each test deletes everything in it. They skip locally without one, and CI runs them against a service container. To run them:

```bash
docker run -d --name knotlore-test-neo4j -p 127.0.0.1:17687:7687 -e NEO4J_AUTH=neo4j/password neo4j:5-community
export NEO4J_TEST_URI=bolt://127.0.0.1:17687   # NEO4J_TEST_USER/NEO4J_TEST_PASSWORD default to neo4j/password
```

The knowledge MCP's tests load `knowledge-mcp/tests/seed_graph.json`, a snapshot of the sample project as the real sink writes it. If you change what the sink writes, `backend/tests/test_seed_graph.py` fails: rerun it with `REGEN_SEED_GRAPH=1`, review the diff and commit the new snapshot (ADR-0038).

## Adding an MCP plugin

A plugin is a folder under `plugins/` with a `plugin.yml` ([ADR-0039](docs/adr/0039-plugin-manifest-v1-discovery-lifecycle-credentials-and-external-registration.md)). The backend finds it at startup; no backend change is needed.

```yaml
manifest_version: 1
id: my-tracker                 # lowercase, digits and dashes; must be unique
label: My Tracker
description: What an assistant can do with it.
tier: example                  # core | maintained | example
transport: streamable-http
run:
  command: ["uv", "run", "--project", ".", "python", "-m", "my_tracker_mcp"]
  port: 8790                   # must not clash with another plugin (8766-8770 are reserved)
  mcp_path: /mcp
health_path: /health           # optional: answers 2xx when healthy
credentials:
  - {key: TRACKER_URL, label: Base URL, secret: false, required: true, placeholder: https://tracker.example.test}
  - {key: TRACKER_TOKEN, label: Token, secret: true, required: true}
```

- Validate it against `plugins/manifest.schema.v1.json`. `backend/tests/test_plugin_manifest.py` checks every manifest in the repo.
- The server must speak Streamable HTTP and bind to `KNOTLORE_BIND` on port `KNOTLORE_MCP_PORT`; the backend sets both.
- A plugin that authenticates each caller declares the header to send in `connect: {headers: {Authorization: "Basic <base64(user:api_token)>"}}`. Values are placeholders, never credentials.
- Credentials reach the process as environment variables. Nothing else from the backend's environment does, apart from `PATH`, the home and temp directories, proxy settings and `UV_*`.
- Give it its own `pyproject.toml`, tests and a CI job. Commit its `uv.lock`.
- **Read-only by default** ([ADR-0041](docs/adr/0041-example-plugins-read-only-by-default-opt-in-writes.md)). Tools that change anything are listed and run only when the plugin's `<PREFIX>_ALLOW_WRITES` field is `true`. Annotate every tool: `readOnlyHint` on reads, `destructiveHint` on anything that can't be undone. Say in the manifest's `description` that, with writes on, anyone who can reach the server acts as the token's owner (a plugin that forwards each caller's own credentials, like `plugins/jenkins/`, says that instead). `plugins/git/` shows the pattern.
- New plugins start at `tier: example`. A plugin becomes `maintained` once a real user depends on it and tests cover it (ADR-0031).

## Pull requests

- One logical change per PR, linked to its issue (`Closes #123`).
- Add or update tests. Bug fixes come with a test that fails without the fix.
- CI (backend, knowledge MCP and plugin tests, `mypy --strict`) must pass.
- Update the spec, the ADRs or `CONTEXT.md` when the change affects them.

## Keep public material generic

Fixtures, samples, docs and issues must use **synthetic data**. Never commit real company documents, rule files, schemas, tracker exports, system names or credentials. Tracker tokens and database passwords belong in local `.env` files or per-source configs, which are never committed.

## Code of Conduct

This project follows the [Contributor Covenant](CODE_OF_CONDUCT.md). By taking part, you agree to uphold it.

## License

By contributing, you agree that your contributions are licensed under the [MIT License](LICENSE).
