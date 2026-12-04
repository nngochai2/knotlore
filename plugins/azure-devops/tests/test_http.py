"""The server over its real transport: Streamable HTTP at /mcp and /health
(ADR-0031, ADR-0039), with Azure DevOps faked behind a mock transport."""

from __future__ import annotations

import json
import socket
import threading
import time
from collections.abc import Iterator

import httpx
import pytest
import uvicorn
from conftest import BASE, FakeAdo, wi_path
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from ado_mcp.client import AdoClient
from ado_mcp.config import AdoConfig
from ado_mcp.server import create_app


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port: int = s.getsockname()[1]
        return port


@pytest.fixture
def served(ado: FakeAdo) -> Iterator[str]:
    config = AdoConfig(base_url=BASE, project="Proj", username="u", password="p", port=_free_port())
    client = AdoClient(BASE, "Proj", "u", "p", transport=httpx.MockTransport(ado))
    server = uvicorn.Server(
        uvicorn.Config(create_app(config, client), host=config.host, port=config.port, log_level="warning")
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
    assert response.json() == {"status": "ok", "project": "Proj"}


async def test_tools_over_streamable_http(served: str, ado: FakeAdo) -> None:
    ado.add(
        "GET",
        wi_path("workitems/101"),
        {"id": 101, "fields": {"System.Title": "Billing export", "System.WorkItemType": "Bug"}, "relations": []},
    )

    async with streamable_http_client(f"{served}/mcp") as (read, write, _):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = await session.list_tools()
            result = await session.call_tool("get_work_item", {"item_id": 101})

    assert "get_work_item" in [t.name for t in tools.tools]
    assert all(t.annotations and t.annotations.readOnlyHint for t in tools.tools)
    body = json.loads(result.content[0].text)  # type: ignore[union-attr]
    assert body["id"] == 101
    assert body["title"] == "Billing export"
