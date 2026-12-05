"""Oracle MCP server: schema, source, dependencies and read-only queries.

Transport: Streamable HTTP at `/mcp`, stateless, JSON responses
(ADR-0031). `GET /health` answers 200 for Knotlore's plugin health check
(ADR-0039).

Read-only (ADR-0041). The server connects as one shared database user, so
anyone who can reach the port reads as that user; the user's grants are the
real limit (`sql/db_setup.sql`).
"""

from __future__ import annotations

from mcp.server.fastmcp import FastMCP
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from .db import Oracle
from .tools import register


def build_server(ora: Oracle) -> FastMCP:
    config = ora.config
    server = FastMCP(
        "Knotlore Oracle",
        host=config.host,
        port=config.port,
        streamable_http_path="/mcp",
        stateless_http=True,
        json_response=True,
    )
    register(server, ora)

    @server.custom_route("/health", methods=["GET"])  # type: ignore[untyped-decorator]
    async def health(_: Request) -> Response:
        return JSONResponse(
            {
                "status": "ok",
                "mode": "thick" if config.thick_mode else "thin",
                "execute_query": "on" if config.enable_execute_query else "off",
            }
        )

    return server


def create_app(ora: Oracle) -> Starlette:
    return build_server(ora).streamable_http_app()
