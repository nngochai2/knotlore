# 0039 — Plugin manifest v1: shape, discovery, lifecycle, credentials and external registration

## Status
Accepted (2026-12-04). Implements #33. Amends ADR-0031 (`meta.yml` becomes `plugin.yml`; third-party servers carry no tier). ADR-0035's tier list still holds.

## Context
ADR-0031 formalises NAA's `meta.yml` as a versioned plugin manifest, but leaves its fields, where manifests live, how the backend runs plugins, and how credentials and external servers are handled to #33. NAA's webapp:

- scans `mcp/*/meta.yml` (`id`, `label`, `cmd`, `host`, `port`, `env_file`, `credentials[]`);
- swaps `python` in `cmd` for its own interpreter, so every server shares the webapp's dependencies;
- writes credentials to `.env` inside each server's source folder;
- has no health check, and every server speaks the deprecated SSE transport.

Knotlore has no authentication (ADR-0032), so anything the API can be told to run, anyone on the subnet can run. In the quickstart (#35) the knowledge MCP is its own compose service, which the backend can't spawn and reaches by a container hostname, not localhost.

Resolved in a `/grilling` session on 2026-12-04.

## Decision

**Manifest.** Each plugin ships a `plugin.yml` next to its code, validated against `plugins/manifest.schema.v1.json`:

```yaml
manifest_version: 1          # integer; missing or unknown is rejected
id: azure-devops             # ^[a-z][a-z0-9-]*$
label: Azure DevOps
description: ...
tier: maintained             # core | maintained | example
transport: streamable-http   # the only value in v1 (ADR-0031)
run:                         # local plugin
  command: ["uv", "run", "--project", ".", "python", "-m", "ado_mcp"]
  port: 8766
  mcp_path: /mcp
health_path: /health         # optional
credentials:
  - {key: ADO_PASSWORD, label: Password, secret: true, required: true, placeholder: ""}
```

NAA's `host` and `env_file` are gone: the backend owns the bind address and the credential file's location.

**Discovery: local plugins come only from disk.** The backend reads `plugin.yml` from the roots in `KNOTLORE_PLUGIN_DIRS` (default `knowledge-mcp/` and `plugins/*/`). An invalid manifest is skipped and logged and returned in `GET /plugins` under `errors` with its path and message; it never stops the backend from starting. Two manifests sharing an `id` or a `run.port` are both rejected, naming both files.

**External plugins are registered through the API, by URL only.** `POST /plugins {id, label, url, description?, health_url?}` stores the registration in SQLite (user data, like Instances). `DELETE /plugins/{id}` removes one. The API never accepts a `run.command`: an unauthenticated endpoint that launches commands would hand the subnet remote code execution. A registration whose `id` is already taken returns `409`. External plugins have **no tier**; the UI shows them as **third-party**. A manifest on disk must declare one of the three tiers.

**Launching a local plugin.**
- `run.command` is executed as an argument vector, with no shell, from the manifest's folder. Knotlore's own manifests use `uv run --project .`, so each plugin gets its own virtualenv.
- The backend sets `KNOTLORE_BIND` (its own bind setting, default `127.0.0.1`) and `KNOTLORE_MCP_PORT` (from `run.port`). Every plugin must honour both.
- The child's environment is an allowlist (`PATH`, `SYSTEMROOT`, `HOME`/`USERPROFILE`, `TEMP`/`TMP`, the proxy variables and a few OS essentials) plus its credential file. The backend's own secrets, such as Azure DevOps adapter tokens (ADR-0037), never reach a plugin.
- Each child runs in its own process group. Stop terminates the whole process tree (`uv` and the Python it spawned) and kills it after 5 s.

**Lifecycle.**
- A per-plugin `enabled` flag in SQLite is set by Start and cleared by Stop. On startup the backend starts every enabled plugin, and on shutdown it stops them all. Core plugins are enabled by default; all others are off.
- Start returns `409` while a `required` credential is unset.
- A plugin is `starting` until its first healthy check, and becomes `unhealthy` if none succeeds within 15 s.
- A child that exits on its own is `crashed`, with the last ~50 lines of its output (stdout and stderr merged, since servers log to either). It is not restarted automatically.
- A local plugin whose port already answers, but not from a process the backend started, is `port in use`. It is not adopted.

**Unmanaged plugins.** `KNOTLORE_PLUGIN_<ID>_URL` (the id upper-cased, `-` as `_`) makes a local plugin unmanaged: the backend only health-checks it at that URL and offers no Start or Stop. The quickstart sets it for the knowledge MCP, which runs as its own compose service.

**Health.** Checked when `GET /plugins` is called, with a 2 s timeout; there is no background poller. With `health_path` (or a registered `health_url`), a `2xx` response is healthy. Without one, a TCP connect to a local port, or any HTTP response from an external URL, counts. External and unmanaged plugins are `reachable` or `unreachable`.

**Credentials.**
- They are written to `<KNOTLORE_DATA_DIR>/plugins/<id>.env` (default data dir `./data`, gitignored), outside the source tree, with mode `0600` on POSIX.
- `PUT /plugins/{id}/credentials {fields}` accepts only the keys the manifest declares. A secret sent empty or left out keeps its current value; an empty non-secret clears it.
- `GET` returns non-secret values, and only `is_set` for secrets.
- A running plugin is not restarted when its credentials change; the UI says a restart is needed to apply them.
- The Azure DevOps plugin's credentials stay separate from the Azure DevOps source adapter's environment variables (ADR-0037).

**Connection details.** The API returns a local plugin's `port` and `mcp_path`, and the UI builds `http://<the hostname the browser used>:<port><mcp_path>`, which is right both on localhost and on a team server. `localhost` is written as `127.0.0.1`, because plugins bind the IPv4 loopback and some clients resolve `localhost` to `::1` first. External plugins show their registered URL. The UI offers a generic MCP-client JSON snippet and a `claude mcp add --transport http` line, and warns when the backend binds to localhost but the page was loaded from another host.

## Amendment (#50): connect headers
A plugin that authenticates each caller, rather than holding a stored token, declares what that caller sends: an optional, additive `connect: {headers: {Name: value}}` in manifest v1. Each value must contain a `<placeholder>`, which catches a real credential committed by mistake. `GET /plugins` returns it as `connect_headers` (empty for external plugins), and the UI puts it in the connection snippets for the user to fill in. Nothing a user fills in is stored.

## Consequences
- The control plane reads manifests and registrations, never a hard-coded server list (ADR-0031).
- Health checks of registered external servers are requests the backend makes to any URL someone on the network gives it, through the environment's proxy. That is the trust ADR-0032 already extends to the subnet; it is revisited with authentication.
- Adding a plugin means adding a folder with a `plugin.yml`; no backend change.
- `psutil` becomes a backend dependency, for killing process trees.
- New settings use the `KNOTLORE_` prefix now: `KNOTLORE_DATA_DIR`, `KNOTLORE_PLUGIN_DIRS`, `KNOTLORE_PLUGIN_<ID>_URL` and `KNOTLORE_BIND`. The existing `LOOM_*` settings are renamed in #36.
- In Docker, local plugins other than the core one can only run if their runtime is in the backend image. v0.1 doesn't put them there; the quickstart needs only the core plugin.
- The Azure DevOps plugin moves to `plugins/azure-devops/` in #33, keeping its read-only tools; ADR-0035's live actions come later. Jira, Git, Jenkins and Oracle follow in their own issue, each migrated to Streamable HTTP.
