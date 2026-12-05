"""The tool catalogue: importing the submodules registers their tools.

`list_tools` and `handle_tool` apply the write gate (JENKINS_ALLOW_WRITES,
ADR-0041) first, then NAA's allow/block lists.
"""

from __future__ import annotations

import httpx
from mcp.types import CallToolResult, Tool

from ..client import JenkinsApiError, JenkinsClient
from ..config import JenkinsConfig
from . import artifacts, builds, jobs, system  # noqa: F401  (import side effect: registration)
from ._base import REGISTRY, Args, Registered, err

ALL_TOOLS: list[Tool] = [entry.tool for entry in REGISTRY.values()]


def _enabled(entry: Registered, config: JenkinsConfig) -> bool:
    return (config.allow_writes or not entry.writes) and config.is_tool_enabled(entry.tool.name)


def list_tools(config: JenkinsConfig) -> list[Tool]:
    return [entry.tool for entry in REGISTRY.values() if _enabled(entry, config)]


def handle_tool(client: JenkinsClient, config: JenkinsConfig, name: str, arguments: Args) -> CallToolResult:
    entry = REGISTRY.get(name)
    if entry is None:
        return err(f"Unknown tool: {name}")
    if entry.writes and not config.allow_writes:
        return err(f"{name} changes Jenkins; set JENKINS_ALLOW_WRITES=true to allow write tools (ADR-0041)")
    if not config.is_tool_enabled(name):
        return err(f"tool {name!r} is disabled on this server (JENKINS_ALLOW_TOOLS / JENKINS_BLOCK_TOOLS)")
    try:
        return entry.handler(client, arguments)
    except JenkinsApiError as exc:
        return err(str(exc))
    except httpx.HTTPError as exc:
        return err(f"Could not reach Jenkins: {exc}")
    except KeyError as exc:
        return err(f"Missing required argument: {exc.args[0]}")
    except (ValueError, TypeError) as exc:
        return err(str(exc))
