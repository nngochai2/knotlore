# 0033 — Frontend: ADRs 0013–0017 apply product-wide, plus an OpenAPI-generated API client

## Status
Accepted (2026-11-25). Extends ADR-0013 to 0017. Amended by [ADR-0047](0047-responsive-workspace-navigation.md) (2026-12-27): the top nav became a header and rail.

## Context
NAA's UI is one large hand-written `index.html` plus one large `app.js` calling an untyped API. It breaks easily because nothing checks that the frontend and backend agree. ADRs 0013–0017 already settle Loom's frontend: a desktop-only top-nav shell with react-router, shadcn/ui on Radix and Tailwind, TanStack Query for server state, and conventions for toasts, confirm dialogs and graph edges. ADRs 0023–0026 add the Landing page, the Rules-page graph preview and the Instances tab on the same stack. The merged product (ADR-0028) adds pages Loom didn't plan: MCP/plugin status and management, and settings.

## Decision
- ADRs 0013–0017 and 0023–0026 govern the **whole Knotlore UI**, including the pages that came from NAA. NAA's UI is not ported; its features are rebuilt on this stack.
- **The TypeScript API client is generated from FastAPI's OpenAPI schema** (e.g. orval or openapi-typescript), never hand-written. A backend contract change that breaks the frontend fails at typecheck in CI, not in the browser.
- The top nav (ADR-0013, already amended to four tabs by ADR-0026) grows beyond Ingest/Rules/Graph/Instances to include MCP/Plugins and Settings. It stays a top nav until there are too many tabs to fit, at which point ADR-0013 is revisited.

## Consequences
- CI gains a frontend job: generate client → typecheck → lint → build. A stale generated client fails the build.
- The built frontend is served by the FastAPI backend, so the product deploys as one service (ADR-0034).

## Amendment (2026-12-05, #34)
- **Tool:** `openapi-typescript` generates `frontend/src/api/schema.d.ts` from the schema, and `openapi-fetch` is the typed client (`src/api/http.ts`). The `api/*.ts` modules keep their function names as thin wrappers, and pages keep their own TanStack Query hooks. `unwrap()` turns a failed call into a thrown `ApiError`. `openapi-typescript` declares a TypeScript 5 peer, so `package.json` overrides it to the project's TypeScript 6.
- **The schema is committed.** `backend/scripts/export_openapi.py` writes `create_app().openapi()` to `frontend/openapi.json` without serving anything or needing Neo4j. `npm run gen:api` turns it into `schema.d.ts`. Both files are committed, and the CI `frontend` job regenerates them and fails on any diff, then typechecks, lints and builds.
- **Response models derive from `app/api/_models.ResponseModel`.** It marks fields that have defaults as required in response schemas, because a response always contains them. Request models keep their optional fields.

## Amendment (2026-12-06, #56)
- **The backend is installed from `backend/uv.lock`.** FastAPI and Pydantic releases change the exported schema, so the stale-client check is only stable with locked versions. CI installs the backend with `uv sync --locked`, and the Docker image installs its dependencies the same way. Both fail if the lock is stale. The knowledge MCP server (`knowledge-mcp/uv.lock`) is installed the same way in CI and its image.
