# Security Policy

## Supported versions

Knotlore is pre-1.0. Only the latest commit on `main` gets security fixes.

## Reporting a vulnerability

Please **don't open a public issue** for a security problem. Report it privately through this repository's **Security → Report a vulnerability** form (GitHub private vulnerability reporting).

Include what you found, the affected component (backend API, knowledge MCP server, an MCP plugin, the frontend), steps to reproduce, and the impact you expect. You'll get an acknowledgement within a week. This is a one-maintainer project, so fixes are best-effort; you'll be kept updated and credited in the fix unless you'd rather not be.

## What is not a vulnerability

Knotlore is designed for a **trusted network** ([ADR-0032](docs/adr/0032-trusted-network-deployment-localhost-default.md)):

- The web UI, the API and the MCP endpoints have **no authentication** in v0.1.
- Every service binds to `127.0.0.1` by default, and `docker-compose.yml` publishes every port on the host's loopback. Exposing it to a network is an explicit operator choice (`KNOTLORE_BIND=0.0.0.0`); change `NEO4J_PASSWORD` from its default first.

## Uploaded documents

Anyone who can reach the web UI can add, replace and remove uploaded Word documents, restore removed ones, and delete a source. Removed and replaced files are kept for 30 days in Knotlore's data folder (the `/data` volume in Docker, which `docker compose down -v` deletes).

Uploads are checked for size and type, and another website open in a browser can't change them (the requests need a custom header). **Not** protected against:

- anyone who can reach the server, and any client that isn't a browser;
- DNS rebinding, which makes an attacker's site the same origin as the server (no `Host` allowlist is applied);
- reading of traffic on the network, which is plain HTTP;
- a valid Word file written to be very slow to parse;
- knowing who did something: the logged address may be a proxy's or Docker's, not the person's.

So "an unauthenticated user on the same network can read the graph, or change the uploaded documents" is expected behaviour, not a vulnerability. Reports that break the localhost-by-default guarantee, leak credentials (tracker tokens, database passwords), or let a document or tracker item trigger code execution or injection are very welcome.

Plugins marked **example** tier (see [ADR-0031](docs/adr/0031-mcp-plugin-manifest-v1-and-support-tiers.md)) are reference implementations with best-effort fixes; please still report issues in them.
