"""The server over its real transport: Streamable HTTP at /mcp and /health
(ADR-0031, ADR-0039), with Jenkins faked behind httpx.MockTransport.

Per-user auth end to end: /mcp refuses a request without credentials, and
each tool call reaches Jenkins with the caller's own Authorization header.
"""

from __future__ import annotations

import json
import socket
import threading
import time
from collections.abc import Iterator

import httpx
import pytest
import uvicorn
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from jenkins_mcp.config import JenkinsConfig
from jenkins_mcp.server import create_app

seen_auth: list[str | None] = []


def _fake_jenkins(request: httpx.Request) -> httpx.Response:
    seen_auth.append(request.headers.get("authorization"))
    return httpx.Response(200, json={"name": "app", "color": "blue"})


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port: int = s.getsockname()[1]
        return port


@pytest.fixture
def served() -> Iterator[str]:
    seen_auth.clear()
    config = JenkinsConfig(url="https://ci.example.test/jenkins", port=_free_port())
    app = create_app(config, transport=httpx.MockTransport(_fake_jenkins))
    server = uvicorn.Server(uvicorn.Config(app, host=config.host, port=config.port, log_level="warning"))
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


def test_health_needs_no_credentials(served: str) -> None:
    response = httpx.get(f"{served}/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "jenkins": "https://ci.example.test/jenkins", "writes": "off"}


def test_mcp_without_credentials_is_401(served: str) -> None:
    response = httpx.post(f"{served}/mcp/", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})

    assert response.status_code == 401
    assert "Authorization" in response.json()["error"]


async def test_tools_run_with_the_callers_own_credentials(served: str) -> None:
    async with httpx.AsyncClient(headers={"Authorization": "Basic YW5hOnRva2Vu"}) as http:
        async with streamable_http_client(f"{served}/mcp", http_client=http) as (read, write, _):
            async with ClientSession(read, write) as session:
                await session.initialize()
                tools = await session.list_tools()
                result = await session.call_tool("jenkins_get_job_status", {"job_name": "team/app"})

    assert "jenkins_safe_restart" not in [t.name for t in tools.tools]
    assert not result.isError
    assert json.loads(result.content[0].text) == {"name": "app", "color": "blue"}  # type: ignore[union-attr]
    assert seen_auth == ["Basic YW5hOnRva2Vu"]
