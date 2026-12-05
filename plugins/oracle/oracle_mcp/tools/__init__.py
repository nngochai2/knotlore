"""The tool catalogue, and how it's put on a FastMCP server.

Each tool is a plain synchronous function `fn(ora, **arguments) -> str`;
`register` exposes it under the same name, docstring and arguments (minus
`ora`), runs it in a worker thread (the Oracle driver blocks), and turns a
`ToolFailure` into an MCP error result. Every tool is read-only (ADR-0041:
Oracle stays read-only).
"""

from __future__ import annotations

import functools
import inspect
from collections.abc import Awaitable, Callable
from typing import Any

import anyio
from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.types import ToolAnnotations

from ..config import OracleConfig
from ..db import Oracle
from . import metadata, query, source
from ._base import ToolFailure

ToolFn = Callable[..., str]

READ_ONLY = ToolAnnotations(readOnlyHint=True, openWorldHint=True)

TOOLS: list[ToolFn] = [
    query.execute_query,
    metadata.describe_object,
    metadata.get_view_definition,
    metadata.list_objects,
    source.get_dependencies,
    source.get_package_source,
    metadata.get_constraints,
    source.search_objects,
    metadata.get_indexes,
    source.get_invalid_objects,
]


def enabled_tools(config: OracleConfig) -> list[ToolFn]:
    """execute_query is left off when ORACLE_ENABLE_EXECUTE_QUERY is false,
    so assistants never see it."""
    return [fn for fn in TOOLS if config.enable_execute_query or fn is not query.execute_query]


def _bind(fn: ToolFn, ora: Oracle) -> Callable[..., Awaitable[str]]:
    signature = inspect.signature(fn, eval_str=True)

    @functools.wraps(fn)
    async def call(**arguments: Any) -> str:
        try:
            return await anyio.to_thread.run_sync(functools.partial(fn, ora, **arguments))
        except ToolFailure as exc:
            raise ToolError(str(exc)) from exc

    # FastMCP reads the arguments from the signature: hide `ora`.
    call.__signature__ = signature.replace(parameters=list(signature.parameters.values())[1:])  # type: ignore[attr-defined]
    return call


def register(server: FastMCP, ora: Oracle) -> None:
    for fn in enabled_tools(ora.config):
        server.add_tool(_bind(fn, ora), name=fn.__name__, description=inspect.getdoc(fn), annotations=READ_ONLY)
