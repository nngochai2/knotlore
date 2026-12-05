"""The tool catalogue and dispatch, against a fake provider: read-only by
default, write tools only with GIT_ALLOW_WRITES (ADR-0041)."""

from __future__ import annotations

import json

from conftest import FakeProvider, make_config

from mcp.types import CallToolResult, TextContent

from git_mcp.tools import SPECS, handle_tool, list_tools


def _text(result: CallToolResult) -> str:
    content = result.content[0]
    assert isinstance(content, TextContent)
    return content.text


READ_TOOLS = {
    "git_list_issues",
    "git_get_issue",
    "git_list_pull_requests",
    "git_get_pull_request",
    "git_get_pull_request_changes",
    "git_get_pull_request_discussions",
}


def test_only_read_tools_are_listed_by_default() -> None:
    names = {t.name for t in list_tools(make_config())}

    assert names == READ_TOOLS
    assert all(t.annotations and t.annotations.readOnlyHint for t in list_tools(make_config()))


def test_allow_writes_lists_every_tool() -> None:
    names = {t.name for t in list_tools(make_config(allow_writes=True))}

    assert names == {spec.tool.name for spec in SPECS}
    assert len(names) == 14


def test_irreversible_tools_are_marked_destructive() -> None:
    destructive = {
        s.tool.name for s in SPECS if s.tool.annotations is not None and s.tool.annotations.destructiveHint
    }

    assert destructive == {"git_delete_issue", "git_merge_pull_request"}


async def test_a_write_tool_is_refused_while_writes_are_off(provider: FakeProvider) -> None:
    result = await handle_tool(provider, make_config(), "git_merge_pull_request", {"pr_number": 3})

    assert result.isError
    assert "GIT_ALLOW_WRITES" in _text(result)
    assert provider.calls == []


async def test_a_write_tool_runs_when_writes_are_allowed(provider: FakeProvider) -> None:
    result = await handle_tool(
        provider, make_config(allow_writes=True), "git_merge_pull_request", {"pr_number": 3, "squash": True}
    )

    assert not result.isError
    assert json.loads(_text(result)) == {"message": "Pull request #3 merged."}
    assert provider.calls == [
        ("merge_pull_request", "group/project", (3,), {"message": None, "squash": True, "remove_source": False})
    ]


async def test_read_tools_use_the_default_repository(provider: FakeProvider) -> None:
    result = await handle_tool(provider, make_config(), "git_list_issues", {"labels": ["bug"]})

    assert json.loads(_text(result))[0]["number"] == 7
    method, repo, _, kwargs = provider.calls[0]
    assert (method, repo) == ("list_issues", "group/project")
    assert kwargs == {"state": "opened", "labels": ["bug"], "assignee": None, "search": None, "per_page": 20}


async def test_repo_id_overrides_the_default(provider: FakeProvider) -> None:
    await handle_tool(provider, make_config(), "git_get_issue", {"issue_number": 7, "repo_id": "other/repo"})

    assert provider.calls == [("get_issue", "other/repo", (7,), {})]


async def test_no_repository_names_the_setting(provider: FakeProvider) -> None:
    result = await handle_tool(
        provider, make_config(provider="github", default_repo=None), "git_get_issue", {"issue_number": 7}
    )

    assert "GITHUB_REPO" in _text(result)
    assert provider.calls == []


async def test_a_missing_argument_is_an_error_not_a_crash(provider: FakeProvider) -> None:
    result = await handle_tool(provider, make_config(), "git_get_issue", {})

    assert _text(result).startswith("Error: missing argument")


async def test_an_unknown_tool_is_an_error(provider: FakeProvider) -> None:
    result = await handle_tool(provider, make_config(allow_writes=True), "git_force_push", {})

    assert "unknown tool" in _text(result)
