"""Azure DevOps Server (on-premises) MCP server: read-only work item tools.

Transport: Streamable HTTP at `/mcp`, stateless, JSON responses
(ADR-0031). `GET /health` answers 200 for Knotlore's plugin health check
(ADR-0039). Auth to Azure DevOps: NTLM with ADO_USERNAME / ADO_PASSWORD.
"""

from __future__ import annotations

import contextlib
import logging
from collections.abc import AsyncIterator
from typing import Any

from mcp.server import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.types import ImageContent, TextContent, Tool
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Mount, Route
from starlette.types import Receive, Scope, Send

from .client import AdoClient
from .config import AdoConfig
from .tools import TOOLS, handle_tool

logger = logging.getLogger("ado-mcp")


def build_server(client: AdoClient) -> Server:
    server: Server = Server("Knotlore Azure DevOps")

    @server.list_tools()  # type: ignore[untyped-decorator,no-untyped-call]
    async def list_tools() -> list[Tool]:
        return TOOLS

    @server.call_tool()  # type: ignore[untyped-decorator]
    async def call_tool(name: str, arguments: dict[str, Any]) -> list[TextContent | ImageContent]:
        return await handle_tool(client, name, arguments)

    return server


def create_app(config: AdoConfig, client: AdoClient | None = None) -> Starlette:
    """The ASGI app. `client` is injectable so tests can serve a fake
    Azure DevOps behind a mock transport."""
    server = build_server(client or AdoClient.from_config(config))
    sessions = StreamableHTTPSessionManager(app=server, json_response=True, stateless=True)

    async def handle_mcp(scope: Scope, receive: Receive, send: Send) -> None:
        await sessions.handle_request(scope, receive, send)

    async def health(_: Request) -> Response:
        return JSONResponse({"status": "ok", "project": config.project})

    @contextlib.asynccontextmanager
    async def lifespan(_: Starlette) -> AsyncIterator[None]:
        async with sessions.run():
            yield

    return Starlette(
        lifespan=lifespan,
        routes=[Route("/health", health, methods=["GET"]), Mount("/mcp", app=handle_mcp)],
    )
