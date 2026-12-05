"""The server over its real transport: Streamable HTTP at /mcp and /health
(ADR-0031, ADR-0039), with Oracle mocked."""

from __future__ import annotations

import json
import socket
import threading
import time
from collections.abc import Iterator
from unittest.mock import MagicMock

import httpx
import pytest
import uvicorn
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from oracle_mcp.config import OracleConfig
from oracle_mcp.db import Oracle
from oracle_mcp.server import create_app

from conftest import BASE_ENV


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port: int = s.getsockname()[1]
        return port


@pytest.fixture
def served(cursor: MagicMock, ora: Oracle) -> Iterator[str]:
    ora.config = OracleConfig.from_env({**BASE_ENV, "KNOTLORE_MCP_PORT": str(_free_port())})
    server = uvicorn.Server(
        uvicorn.Config(create_app(ora), host=ora.config.host, port=ora.config.port, log_level="warning")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started:
        if time.monotonic() > deadline:
            raise RuntimeError("server did not start")
        time.sleep(0.05)
    yield f"http://{ora.config.host}:{ora.config.port}"
    server.should_exit = True
    thread.join(timeout=5)


def test_health(served: str) -> None:
    response = httpx.get(f"{served}/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "mode": "thin", "execute_query": "on"}


async def test_tools_over_streamable_http(served: str, cursor: MagicMock) -> None:
    cursor.description = [("N",)]
    cursor.fetchmany.return_value = [(1,)]

    async with streamable_http_client(f"{served}/mcp") as (read, write, _):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = await session.list_tools()
            ok = await session.call_tool("execute_query", {"sql": "SELECT 1 n FROM dual"})
            refused = await session.call_tool("execute_query", {"sql": "DELETE FROM orders"})

    assert len(tools.tools) == 10
    assert all(t.annotations and t.annotations.readOnlyHint for t in tools.tools)
    assert "ora" not in json.dumps(tools.tools[0].inputSchema)
    assert not ok.isError
    assert json.loads(ok.content[0].text)["rows"] == [{"n": 1}]  # type: ignore[union-attr]
    assert refused.isError
    assert "Only SELECT" in refused.content[0].text  # type: ignore[union-attr]
