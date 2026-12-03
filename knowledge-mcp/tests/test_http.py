"""The server over its real transport: Streamable HTTP at /mcp, and /health
(ADR-0031, ADR-0038)."""

from __future__ import annotations

import socket
import threading
import time
from collections.abc import Iterator

import httpx
import pytest
import uvicorn
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from neo4j import GraphDatabase

from knowledge_mcp.graph import GraphReader
from knowledge_mcp.server import build_server
from knowledge_mcp.settings import Settings

pytestmark = pytest.mark.neo4j


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port: int = s.getsockname()[1]
        return port


@pytest.fixture
def served(graph: GraphReader) -> Iterator[str]:
    settings = Settings(port=_free_port())
    app = build_server(graph, settings).streamable_http_app()
    server = uvicorn.Server(uvicorn.Config(app, host=settings.bind, port=settings.port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started:
        assert time.monotonic() < deadline, "server did not start"
        time.sleep(0.05)
    try:
        yield f"http://{settings.bind}:{settings.port}"
    finally:
        server.should_exit = True
        thread.join(timeout=10)


async def test_a_client_calls_a_tool_over_streamable_http(served: str) -> None:
    async with streamable_http_client(f"{served}/mcp") as (read, write, _):
        async with ClientSession(read, write) as session:
            await session.initialize()
            result = await session.call_tool("graph_overview", {})

    assert not result.isError
    assert result.structuredContent is not None
    assert result.structuredContent["counts"]["ISSUE"] == 3


def test_health_reports_neo4j_and_the_schema_version(served: str) -> None:
    response = httpx.get(f"{served}/health")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok" and body["neo4j"] == "ok"
    assert body["schema_version"]


async def test_health_is_503_when_neo4j_is_unreachable() -> None:
    driver = GraphDatabase.driver("bolt://127.0.0.1:1", auth=("neo4j", "x"), connection_timeout=1)
    try:
        app = build_server(GraphReader(driver), Settings()).streamable_http_app()
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as client:
            response = await client.get("/health")
    finally:
        driver.close()

    assert response.status_code == 503
    assert response.json()["neo4j"] == "unreachable"
