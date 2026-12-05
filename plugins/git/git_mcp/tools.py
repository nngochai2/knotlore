"""The Git tools: issues and pull/merge requests, GitLab or GitHub.

Read tools are always on. Write tools are listed and run only when
`GIT_ALLOW_WRITES` is true (ADR-0041): Knotlore has no authentication, so
whoever reaches this server acts with its token. Every tool carries MCP
annotations, so clients can tell reads from writes and ask before a
destructive call.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import anyio
from mcp.types import CallToolResult, TextContent, Tool, ToolAnnotations

from .config import GitConfig
from .provider import GitProvider

logger = logging.getLogger("git-mcp")

READ = ToolAnnotations(readOnlyHint=True, openWorldHint=True)
WRITE = ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=True)
DESTRUCTIVE = ToolAnnotations(readOnlyHint=False, destructiveHint=True, openWorldHint=True)

_REPO = {
    "type": "string",
    "description": "Repository: 'owner/repo' on GitHub; a project ID or 'group/project' on GitLab. "
    "Defaults to the configured repository.",
}
_ISSUE = {"type": "integer", "description": "Issue number (IID on GitLab)."}
_PR = {"type": "integer", "description": "Pull request number (merge request IID on GitLab)."}


def _schema(properties: dict[str, Any], required: list[str] | None = None) -> dict[str, Any]:
    return {"type": "object", "properties": {**properties, "repo_id": _REPO}, "required": required or []}


Handler = Callable[[GitProvider, str, dict[str, Any]], Any]


@dataclass(frozen=True)
class _Spec:
    tool: Tool
    run: Handler

    @property
    def writes(self) -> bool:
        annotations = self.tool.annotations
        return annotations is None or annotations.readOnlyHint is not True


def _per_page(args: dict[str, Any]) -> int:
    """1-100: GitLab's own cap, and plenty for an assistant."""
    return max(1, min(int(args.get("per_page", 20)), 100))


def _opt_list(args: dict[str, Any], key: str) -> list[str] | None:
    value = args.get(key)
    return [str(v) for v in value] if isinstance(value, list) else None


def _opt_str(args: dict[str, Any], key: str) -> str | None:
    value = args.get(key)
    return str(value) if value is not None else None


def _opt_int(args: dict[str, Any], key: str) -> int | None:
    value = args.get(key)
    return int(value) if value is not None else None


SPECS: list[_Spec] = [
    # ── issues ──
    _Spec(
        Tool(
            name="git_list_issues",
            description="List issues in the repository.",
            inputSchema=_schema(
                {
                    "state": {"type": "string", "enum": ["opened", "open", "closed", "all"], "default": "opened"},
                    "labels": {"type": "array", "items": {"type": "string"}},
                    "assignee": {"type": "string", "description": "Assignee username."},
                    "search": {"type": "string", "description": "Text search (GitLab only)."},
                    "per_page": {"type": "integer", "default": 20, "minimum": 1, "maximum": 100},
                }
            ),
            annotations=READ,
        ),
        lambda p, repo, a: p.list_issues(
            repo,
            state=str(a.get("state", "opened")),
            labels=_opt_list(a, "labels"),
            assignee=_opt_str(a, "assignee"),
            search=_opt_str(a, "search"),
            per_page=_per_page(a),
        ),
    ),
    _Spec(
        Tool(
            name="git_get_issue",
            description="Get one issue in full.",
            inputSchema=_schema({"issue_number": _ISSUE}, ["issue_number"]),
            annotations=READ,
        ),
        lambda p, repo, a: p.get_issue(repo, int(a["issue_number"])),
    ),
    _Spec(
        Tool(
            name="git_create_issue",
            description="Create an issue.",
            inputSchema=_schema(
                {
                    "title": {"type": "string"},
                    "description": {"type": "string", "description": "Body, Markdown."},
                    "labels": {"type": "array", "items": {"type": "string"}},
                    "assignees": {"type": "array", "items": {"type": "string"}, "description": "Usernames."},
                    "milestone_id": {"type": "integer"},
                    "due_date": {"type": "string", "description": "YYYY-MM-DD (GitLab only)."},
                },
                ["title"],
            ),
            annotations=WRITE,
        ),
        lambda p, repo, a: p.create_issue(
            repo,
            title=str(a["title"]),
            description=_opt_str(a, "description"),
            labels=_opt_list(a, "labels"),
            assignees=_opt_list(a, "assignees"),
            milestone_id=_opt_int(a, "milestone_id"),
            due_date=_opt_str(a, "due_date"),
        ),
    ),
    _Spec(
        Tool(
            name="git_update_issue",
            description="Edit an issue's title, description, labels, assignees or state.",
            inputSchema=_schema(
                {
                    "issue_number": _ISSUE,
                    "title": {"type": "string"},
                    "description": {"type": "string"},
                    "labels": {"type": "array", "items": {"type": "string"}},
                    "state_event": {"type": "string", "enum": ["close", "reopen"]},
                    "assignees": {"type": "array", "items": {"type": "string"}},
                },
                ["issue_number"],
            ),
            annotations=WRITE,
        ),
        lambda p, repo, a: p.update_issue(
            repo,
            int(a["issue_number"]),
            title=_opt_str(a, "title"),
            description=_opt_str(a, "description"),
            labels=_opt_list(a, "labels"),
            state_event=_opt_str(a, "state_event"),
            assignees=_opt_list(a, "assignees"),
        ),
    ),
    _Spec(
        Tool(
            name="git_close_issue",
            description="Close an issue.",
            inputSchema=_schema({"issue_number": _ISSUE}, ["issue_number"]),
            annotations=WRITE,
        ),
        lambda p, repo, a: {"message": p.close_issue(repo, int(a["issue_number"]))},
    ),
    _Spec(
        Tool(
            name="git_delete_issue",
            description="Delete an issue permanently (GitLab only; needs the Owner role). Can't be undone.",
            inputSchema=_schema({"issue_number": _ISSUE}, ["issue_number"]),
            annotations=DESTRUCTIVE,
        ),
        lambda p, repo, a: {"message": p.delete_issue(repo, int(a["issue_number"]))},
    ),
    _Spec(
        Tool(
            name="git_link_issues",
            description="Link two issues. GitLab: a native issue link. GitHub: a comment that references the other issue.",
            inputSchema=_schema(
                {
                    "issue_number": _ISSUE,
                    "target_issue_number": {"type": "integer"},
                    "link_type": {
                        "type": "string",
                        "enum": ["relates_to", "blocks", "is_blocked_by"],
                        "default": "relates_to",
                    },
                },
                ["issue_number", "target_issue_number"],
            ),
            annotations=WRITE,
        ),
        lambda p, repo, a: {
            "message": p.link_issues(
                repo,
                int(a["issue_number"]),
                int(a["target_issue_number"]),
                str(a.get("link_type", "relates_to")),
            )
        },
    ),
    # ── pull / merge requests ──
    _Spec(
        Tool(
            name="git_list_pull_requests",
            description="List pull requests (merge requests on GitLab).",
            inputSchema=_schema(
                {
                    "state": {
                        "type": "string",
                        "enum": ["opened", "open", "closed", "merged", "all"],
                        "default": "opened",
                    },
                    "source_branch": {"type": "string"},
                    "target_branch": {"type": "string"},
                    "author": {"type": "string", "description": "Author username."},
                    "search": {"type": "string", "description": "Text search (GitLab only)."},
                    "per_page": {"type": "integer", "default": 20, "minimum": 1, "maximum": 100},
                }
            ),
            annotations=READ,
        ),
        lambda p, repo, a: p.list_pull_requests(
            repo,
            state=str(a.get("state", "opened")),
            source_branch=_opt_str(a, "source_branch"),
            target_branch=_opt_str(a, "target_branch"),
            author=_opt_str(a, "author"),
            search=_opt_str(a, "search"),
            per_page=_per_page(a),
        ),
    ),
    _Spec(
        Tool(
            name="git_get_pull_request",
            description="Get one pull request in full.",
            inputSchema=_schema({"pr_number": _PR}, ["pr_number"]),
            annotations=READ,
        ),
        lambda p, repo, a: p.get_pull_request(repo, int(a["pr_number"])),
    ),
    _Spec(
        Tool(
            name="git_get_pull_request_changes",
            description="Get a pull request's changed files and their diffs.",
            inputSchema=_schema({"pr_number": _PR}, ["pr_number"]),
            annotations=READ,
        ),
        lambda p, repo, a: p.get_pull_request_changes(repo, int(a["pr_number"])),
    ),
    _Spec(
        Tool(
            name="git_get_pull_request_discussions",
            description="Get a pull request's comments and review discussions.",
            inputSchema=_schema({"pr_number": _PR}, ["pr_number"]),
            annotations=READ,
        ),
        lambda p, repo, a: p.get_pull_request_discussions(repo, int(a["pr_number"])),
    ),
    _Spec(
        Tool(
            name="git_create_pull_request_note",
            description="Comment on a pull request.",
            inputSchema=_schema(
                {"pr_number": _PR, "body": {"type": "string", "description": "Markdown."}}, ["pr_number", "body"]
            ),
            annotations=WRITE,
        ),
        lambda p, repo, a: p.create_pull_request_note(repo, int(a["pr_number"]), str(a["body"])),
    ),
    _Spec(
        Tool(
            name="git_approve_pull_request",
            description="Approve a pull request.",
            inputSchema=_schema({"pr_number": _PR}, ["pr_number"]),
            annotations=WRITE,
        ),
        lambda p, repo, a: {"message": p.approve_pull_request(repo, int(a["pr_number"]))},
    ),
    _Spec(
        Tool(
            name="git_merge_pull_request",
            description="Merge a pull request. Can't be undone.",
            inputSchema=_schema(
                {
                    "pr_number": _PR,
                    "message": {"type": "string", "description": "Merge commit message."},
                    "squash": {"type": "boolean", "default": False},
                    "remove_source_branch": {"type": "boolean", "default": False},
                },
                ["pr_number"],
            ),
            annotations=DESTRUCTIVE,
        ),
        lambda p, repo, a: {
            "message": p.merge_pull_request(
                repo,
                int(a["pr_number"]),
                message=_opt_str(a, "message"),
                squash=bool(a.get("squash", False)),
                remove_source=bool(a.get("remove_source_branch", False)),
            )
        },
    ),
]

_BY_NAME = {spec.tool.name: spec for spec in SPECS}


def list_tools(config: GitConfig) -> list[Tool]:
    return [spec.tool for spec in SPECS if config.allow_writes or not spec.writes]


def _text(data: object) -> CallToolResult:
    return CallToolResult(content=[TextContent(type="text", text=json.dumps(data, indent=2, default=str))])


def _error(message: str) -> CallToolResult:
    """An MCP error result (`isError`), so a client can tell a refused or
    failed call from a successful one."""
    return CallToolResult(content=[TextContent(type="text", text=f"Error: {message}")], isError=True)


async def handle_tool(
    provider: GitProvider, config: GitConfig, name: str, arguments: dict[str, Any]
) -> CallToolResult:
    spec = _BY_NAME.get(name)
    if spec is None:
        return _error(f"unknown tool {name!r}")
    if spec.writes and not config.allow_writes:
        return _error(f"{name} changes the repository; set GIT_ALLOW_WRITES=true to allow write tools (ADR-0041)")
    repo = str(arguments.get("repo_id") or config.default_repo or "")
    if not repo:
        key = "GITHUB_REPO" if config.provider == "github" else "GITLAB_PROJECT_ID"
        return _error(f"pass repo_id, or set {key} for a default repository")
    try:
        result = await anyio.to_thread.run_sync(lambda: spec.run(provider, repo, arguments))
    except KeyError as exc:
        return _error(f"missing argument {exc}")
    except (ValueError, TypeError) as exc:
        return _error(str(exc))
    except Exception as exc:  # the provider's own error (HTTP 404, permissions...), shown to the caller
        logger.exception("tool %s failed", name)
        return _error(str(exc))
    return _text(result)
