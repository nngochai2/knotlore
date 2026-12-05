# 0041 — Example plugins: read-only by default, write tools by opt-in

## Status
Accepted (2026-12-05). Implements #46. Builds on ADR-0031 and ADR-0035 (tiers), ADR-0032 (no auth) and ADR-0039 (manifest, credentials).

## Context
#46 moves NAA's example-tier plugins (Git, Jenkins, Oracle, Jira) into `plugins/`; Jira was deferred to #54. Unlike the maintained Azure DevOps plugin, which is read-only, three of them can change things:

- **Git** can merge and approve pull requests, and create, update, close, delete and link issues;
- **Jenkins** can delete, create, rename and reconfigure jobs, trigger, stop, replay and delete builds, take nodes offline, and restart the server;
- **Jira** can create, update, transition and link issues (deferred to #54; this ADR applies when it lands).

Knotlore has no authentication (ADR-0032). Anyone who can reach a plugin's port acts with the token stored for it, so an assistant, or a teammate's assistant, could merge, delete or restart through a server its owner configured only to read.

Resolved in a `/grilling` session on 2026-12-05.

## Decision
- **Read-only by default.** A plugin with write tools lists and runs only its read tools unless its `<PREFIX>_ALLOW_WRITES` setting is `true` (`GIT_ALLOW_WRITES`, `JENKINS_ALLOW_WRITES`, `JIRA_ALLOW_WRITES`). It's an ordinary non-secret credential field in the plugin's manifest, so turning writes on is a deliberate act on the MCP/Plugins page. A write tool called while writes are off returns an error that names the setting.
- **Every tool carries MCP annotations.** Read tools get `readOnlyHint: true`. Write tools get `readOnlyHint: false`, and those that delete or can't be undone (deleting issues, jobs and builds, merging, replacing a job's config, stopping or replaying a build, quiet-down, restarting) also get `destructiveHint: true`, so clients can ask before running them.
- **Jenkins authenticates each caller.** It stores no Jenkins credentials: every `/mcp` request carries the caller's own `Authorization` header, which is forwarded to Jenkins, and a request without one gets 401. So Jenkins writes are attributed to the user who made them and limited by their Jenkins permissions. The write gate still applies, against accidents rather than impersonation, and NAA's `JENKINS_ALLOW_TOOLS`/`JENKINS_BLOCK_TOOLS` lists narrow it further. Showing the header in the Connect dialog is #50.
- **Oracle stays read-only.** Its `execute_query` accepts a single SELECT only, as fixed by NAA #44, accepts only a statement that starts with SELECT or WITH once comments are stripped, refuses `SELECT ... FOR UPDATE` and inline PL/SQL (`WITH FUNCTION`), and runs inside `SET TRANSACTION READ ONLY`. The database user's grants remain the real limit (a SELECT can still call an existing function that writes in an autonomous transaction): the plugin connects as one shared user, so anyone who can reach it reads as that user.
- **Each example plugin stands alone:** its own `pyproject.toml`, `uv.lock`, tests, `mypy --strict` and CI job, with the same Streamable HTTP + `/health` shape as `plugins/azure-devops/`. There's no shared plugin library.
- **Ports:** git 8767, jenkins 8768, oracle 8769, jira 8770.

## Consequences
- An operator who wants an assistant to merge or trigger builds sets one field and restarts the plugin. Nobody gets write access by accident.
- Per-user attribution for writes is still missing for the Git plugin, which holds a token: whoever reaches the port acts as the token's owner. Jenkins already has it, and NAA's Jira forwards each caller's own token too (#54). That's ADR-0032's revisit trigger, and it's now documented next to the setting.
