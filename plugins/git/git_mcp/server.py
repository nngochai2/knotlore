"""Git MCP server: GitLab/GitHub issues and pull requests (ADR-0041).

Transport: Streamable HTTP at `/mcp`, stateless, JSON responses
(ADR-0031). `GET /health` answers 200 for Knotlore's plugin health check
(ADR-0039).
"""

from __future__ import annotations

import contextlib
from collections.abc import AsyncIterator
from typing import Any

from mcp.server import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.types import CallToolResult, Tool
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Mount, Route
from starlette.types import Receive, Scope, Send

from .config import GitConfig
from .provider import GitProvider, make_provider
from .tools import handle_tool, list_tools


def build_server(provider: GitProvider, config: GitConfig) -> Server:
    server: Server = Server("Knotlore Git")

    @server.list_tools()  # type: ignore[untyped-decorator,no-untyped-call]
    async def _list_tools() -> list[Tool]:
        return list_tools(config)

    @server.call_tool()  # type: ignore[untyped-decorator]
    async def _call_tool(name: str, arguments: dict[str, Any]) -> CallToolResult:
        return await handle_tool(provider, config, name, arguments)

    return server


def create_app(config: GitConfig, provider: GitProvider | None = None) -> Starlette:
    """The ASGI app. `provider` is injectable so tests can serve a fake."""
    server = build_server(provider or make_provider(config), config)
    sessions = StreamableHTTPSessionManager(app=server, json_response=True, stateless=True)

    async def handle_mcp(scope: Scope, receive: Receive, send: Send) -> None:
        await sessions.handle_request(scope, receive, send)

    async def health(_: Request) -> Response:
        return JSONResponse(
            {"status": "ok", "provider": config.provider, "writes": "allowed" if config.allow_writes else "off"}
        )

    @contextlib.asynccontextmanager
    async def lifespan(_: Starlette) -> AsyncIterator[None]:
        async with sessions.run():
            yield

    return Starlette(
        lifespan=lifespan,
        routes=[Route("/health", health, methods=["GET"]), Mount("/mcp", app=handle_mcp)],
    )
