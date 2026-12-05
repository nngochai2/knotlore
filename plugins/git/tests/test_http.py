"""The server over its real transport: Streamable HTTP at /mcp and /health
(ADR-0031, ADR-0039), with the provider faked."""

from __future__ import annotations

import json
import socket
import threading
import time
from collections.abc import Iterator

import httpx
import pytest
import uvicorn
from conftest import FakeProvider, make_config
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from git_mcp.server import create_app


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port: int = s.getsockname()[1]
        return port


@pytest.fixture
def served(provider: FakeProvider) -> Iterator[str]:
    config = make_config(port=_free_port())
    server = uvicorn.Server(
        uvicorn.Config(create_app(config, provider), host=config.host, port=config.port, log_level="warning")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started:
        if time.monotonic() > deadline:
            raise RuntimeError("server did not start")
        time.sleep(0.05)
    yield f"http://{config.host}:{config.port}"
    server.should_exit = True
    thread.join(timeout=5)


def test_health(served: str) -> None:
    response = httpx.get(f"{served}/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "provider": "gitlab", "writes": "off"}


async def test_tools_over_streamable_http(served: str) -> None:
    async with streamable_http_client(f"{served}/mcp") as (read, write, _):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = await session.list_tools()
            result = await session.call_tool("git_get_pull_request_changes", {"pr_number": 3})

    assert "git_merge_pull_request" not in [t.name for t in tools.tools]
    assert all(t.annotations and t.annotations.readOnlyHint for t in tools.tools)
    body = json.loads(result.content[0].text)  # type: ignore[union-attr]
    assert body[0]["new_path"] == "src/a.py"
