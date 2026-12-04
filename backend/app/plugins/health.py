"""Health probes (ADR-0039): checked on request, with a short timeout.

`http_ok` wants a 2xx (a health endpoint); `http_any` accepts any HTTP
response (an MCP URL without a health endpoint answers 405 or 406 to a
plain GET, which still proves it's up); `tcp` only needs the port to
accept a connection. The HTTP transport and the TCP connect are injectable
so tests need no network.
"""

from __future__ import annotations

import socket
from collections.abc import Callable

import httpx

TcpConnect = Callable[[str, int, float], bool]


def _tcp_connect(host: str, port: int, timeout: float) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


class Prober:
    def __init__(
        self,
        transport: httpx.BaseTransport | None = None,
        tcp_connect: TcpConnect = _tcp_connect,
        timeout: float = 2.0,
    ) -> None:
        self._transport = transport
        self._tcp_connect = tcp_connect
        self._timeout = timeout

    def _get(self, url: str, via_proxy: bool) -> httpx.Response | None:
        # Local and unmanaged plugins are probed directly (a corporate proxy
        # can't reach this machine's ports); external ones honour the
        # environment's proxy settings, like any other outbound request.
        try:
            with httpx.Client(transport=self._transport, timeout=self._timeout, trust_env=via_proxy) as client:
                return client.get(url)
        except httpx.HTTPError:
            return None

    def http_ok(self, url: str, via_proxy: bool = False) -> bool:
        response = self._get(url, via_proxy)
        return response is not None and response.is_success

    def http_any(self, url: str, via_proxy: bool = False) -> bool:
        return self._get(url, via_proxy) is not None

    def tcp(self, host: str, port: int) -> bool:
        return self._tcp_connect(host, port, self._timeout)
