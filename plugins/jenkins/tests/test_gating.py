"""Read-only by default; write tools only with JENKINS_ALLOW_WRITES; NAA's
allow/block lists applied after that (ADR-0041)."""

from __future__ import annotations

import httpx
from mcp.types import TextContent

from jenkins_mcp.client import JenkinsClient
from jenkins_mcp.config import JenkinsConfig
from jenkins_mcp.tools import ALL_TOOLS, handle_tool, list_tools

URL = "https://ci.example.test/jenkins"


def _never_called(request: httpx.Request) -> httpx.Response:
    raise AssertionError(f"Jenkins was called: {request.method} {request.url}")


def _client() -> JenkinsClient:
    return JenkinsClient(URL, "Basic dTp0", transport=httpx.MockTransport(_never_called))


def test_only_read_tools_are_listed_by_default() -> None:
    tools = list_tools(JenkinsConfig(url=URL))

    assert len(tools) == 22
    assert all(t.annotations and t.annotations.readOnlyHint for t in tools)


def test_allow_writes_lists_all_38_tools() -> None:
    assert len(list_tools(JenkinsConfig(url=URL, allow_writes=True))) == len(ALL_TOOLS) == 38


def test_irreversible_tools_are_marked_destructive() -> None:
    destructive = {t.name for t in ALL_TOOLS if t.annotations and t.annotations.destructiveHint}

    assert destructive == {
        "jenkins_delete_job",
        "jenkins_update_job_config",
        "jenkins_delete_build",
        "jenkins_stop_build",
        "jenkins_replay_build",
        "jenkins_quiet_down",
        "jenkins_safe_restart",
    }


def test_a_write_tool_is_refused_while_writes_are_off() -> None:
    result = handle_tool(_client(), JenkinsConfig(url=URL), "jenkins_safe_restart", {})

    assert result.isError
    content = result.content[0]
    assert isinstance(content, TextContent)
    assert "JENKINS_ALLOW_WRITES" in content.text


def test_the_block_list_still_applies_once_writes_are_on() -> None:
    config = JenkinsConfig(url=URL, allow_writes=True, block_tools=frozenset({"jenkins_safe_restart"}))

    assert "jenkins_safe_restart" not in {t.name for t in list_tools(config)}
    assert handle_tool(_client(), config, "jenkins_safe_restart", {}).isError


def test_the_allow_list_cannot_switch_writes_on() -> None:
    config = JenkinsConfig(url=URL, allow_tools=frozenset({"jenkins_trigger_build", "jenkins_get_version"}))

    assert [t.name for t in list_tools(config)] == ["jenkins_get_version"]
    assert handle_tool(_client(), config, "jenkins_trigger_build", {"job_name": "x"}).isError


def test_new_job_names_must_be_a_single_segment() -> None:
    config = JenkinsConfig(url=URL, allow_writes=True)

    result = handle_tool(_client(), config, "jenkins_rename_job", {"job_name": "a", "new_name": "x/y"})

    assert result.isError
    content = result.content[0]
    assert isinstance(content, TextContent)
    assert "without slashes" in content.text
