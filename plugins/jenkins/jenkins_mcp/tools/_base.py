"""Registration helpers shared by the tool modules.

Every tool is registered with MCP annotations (ADR-0041): `read_only`
tools get `readOnlyHint`; the rest are writes, listed and run only when
JENKINS_ALLOW_WRITES is on, and `destructive` ones (deletes, config
replacement, quiet-down, restart) also get `destructiveHint`.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from mcp.types import CallToolResult, TextContent, Tool, ToolAnnotations

from ..client import JenkinsClient

Args = dict[str, Any]
Handler = Callable[[JenkinsClient, Args], CallToolResult]

READ = ToolAnnotations(readOnlyHint=True, openWorldHint=True)
WRITE = ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=True)
DESTRUCTIVE = ToolAnnotations(readOnlyHint=False, destructiveHint=True, openWorldHint=True)


@dataclass(frozen=True)
class Registered:
    tool: Tool
    handler: Handler

    @property
    def writes(self) -> bool:
        return self.tool.annotations is None or self.tool.annotations.readOnlyHint is not True


REGISTRY: dict[str, Registered] = {}

JOB = {
    "job_name": {
        "type": "string",
        "description": "Full job name; use 'folder/sub/job' for jobs inside folders.",
    }
}
BUILD = {
    "build_number": {"type": "integer", "description": "Build number. Omit for the last build."},
}


def fmt(data: object) -> CallToolResult:
    return CallToolResult(content=[TextContent(type="text", text=json.dumps(data, indent=2, default=str))])


def text(value: str) -> CallToolResult:
    return CallToolResult(content=[TextContent(type="text", text=value)])


def err(message: str) -> CallToolResult:
    """An MCP error result (`isError`), so a client can tell a refused or
    failed call from a successful one."""
    return CallToolResult(content=[TextContent(type="text", text=f"Error: {message}")], isError=True)


def tool(
    name: str,
    description: str,
    properties: dict[str, Any] | None = None,
    required: list[str] | None = None,
    *,
    read_only: bool = False,
    destructive: bool = False,
) -> Callable[[Handler], Handler]:
    """Register a handler `fn(client, arguments)` as an MCP tool."""

    def register(fn: Handler) -> Handler:
        annotations = READ if read_only else DESTRUCTIVE if destructive else WRITE
        REGISTRY[name] = Registered(
            Tool(
                name=name,
                description=description,
                annotations=annotations,
                inputSchema={"type": "object", "properties": properties or {}, "required": required or []},
            ),
            fn,
        )
        return fn

    return register
