"""Jenkins MCP server: jobs, builds and nodes, with per-user auth.

Transport: Streamable HTTP at `/mcp`, stateless, JSON responses
(ADR-0031). `GET /health` answers 200 for Knotlore's plugin health check
(ADR-0039) and needs no credentials.

The server holds no Jenkins credentials. Every `/mcp` request must carry
the caller's own `Authorization: Basic base64(user:api_token)` (or Bearer)
header, which is forwarded to Jenkins, so each call runs with that user's
Jenkins permissions. A request without one gets 401 before MCP sees it.
"""

from __future__ import annotations

import contextlib
from collections.abc import AsyncIterator, Callable
from typing import Any

import anyio
import httpx
from mcp.server import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.types import CallToolResult, Tool
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Mount, Route
from starlette.types import Receive, Scope, Send

from .auth import MissingCredentialsError, authorization_from_headers, resolve_client_from_headers
from .client import JenkinsClient
from .config import JenkinsConfig
from .tools import handle_tool, list_tools

ClientFactory = Callable[[Request], JenkinsClient]


def build_server(config: JenkinsConfig, client_for: ClientFactory) -> Server:
    server: Server = Server("Knotlore Jenkins")

    @server.list_tools()  # type: ignore[untyped-decorator,no-untyped-call]
    async def _list_tools() -> list[Tool]:
        return list_tools(config)

    @server.call_tool()  # type: ignore[untyped-decorator]
    async def _call_tool(name: str, arguments: dict[str, Any]) -> CallToolResult:
        request = server.request_context.request
        if not isinstance(request, Request):
            raise RuntimeError("no HTTP request behind this tool call")
        client = client_for(request)
        try:
            # The Jenkins client is synchronous: run it off the event loop.
            return await anyio.to_thread.run_sync(lambda: handle_tool(client, config, name, arguments))
        finally:
            client.close()  # one client per call, carrying this caller's credentials

    return server


def create_app(config: JenkinsConfig, transport: httpx.BaseTransport | None = None) -> Starlette:
    """The ASGI app. `transport` is injectable so tests can serve a fake
    Jenkins behind httpx.MockTransport."""

    def client_for(request: Request) -> JenkinsClient:
        return resolve_client_from_headers(request.headers, config, transport=transport)

    server = build_server(config, client_for)
    sessions = StreamableHTTPSessionManager(app=server, json_response=True, stateless=True)

    async def handle_mcp(scope: Scope, receive: Receive, send: Send) -> None:
        try:
            authorization_from_headers(Request(scope).headers)
        except MissingCredentialsError as exc:
            response = JSONResponse(
                {"error": str(exc)}, status_code=401, headers={"WWW-Authenticate": 'Basic realm="Jenkins"'}
            )
            await response(scope, receive, send)
            return
        await sessions.handle_request(scope, receive, send)

    async def health(_: Request) -> Response:
        return JSONResponse(
            {"status": "ok", "jenkins": config.url, "writes": "allowed" if config.allow_writes else "off"}
        )

    @contextlib.asynccontextmanager
    async def lifespan(_: Starlette) -> AsyncIterator[None]:
        async with sessions.run():
            yield

    return Starlette(
        lifespan=lifespan,
        routes=[Route("/health", health, methods=["GET"]), Mount("/mcp", app=handle_mcp)],
    )
