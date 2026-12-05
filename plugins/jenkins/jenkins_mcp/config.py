"""Jenkins MCP configuration, read once from the environment.

Knotlore's backend passes the plugin's settings (`<data dir>/plugins/
jenkins.env`) as environment variables, plus `KNOTLORE_BIND` and
`KNOTLORE_MCP_PORT` (ADR-0039). There are no Jenkins credentials here: each
caller sends its own (`auth.py`).
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass

DEFAULT_PORT = 8768
_FALSE = {"false", "0", "no", "off"}
_TRUE = {"true", "1", "yes", "on"}


class ConfigError(ValueError):
    pass


def _csv(value: str | None) -> frozenset[str]:
    return frozenset(part.strip() for part in (value or "").split(",") if part.strip())


@dataclass(frozen=True)
class JenkinsConfig:
    url: str
    ssl_verify: bool = True
    timeout: float = 30.0
    allow_writes: bool = False
    allow_tools: frozenset[str] = frozenset()
    block_tools: frozenset[str] = frozenset()
    host: str = "127.0.0.1"
    port: int = DEFAULT_PORT

    def is_tool_enabled(self, name: str) -> bool:
        """NAA's lists, applied after the write gate (ADR-0041): the allow
        list, when set, wins over the block list."""
        if self.allow_tools:
            return name in self.allow_tools
        return name not in self.block_tools

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> JenkinsConfig:
        env = os.environ if env is None else env
        url = (env.get("JENKINS_URL") or "").strip()
        if not url:
            raise ConfigError("missing required environment variable: JENKINS_URL")
        raw_timeout = env.get("JENKINS_TIMEOUT") or "30"
        try:
            timeout = float(raw_timeout)
        except ValueError:
            raise ConfigError(f"JENKINS_TIMEOUT must be a number of seconds, got {raw_timeout!r}") from None
        return cls(
            url=url.rstrip("/"),
            ssl_verify=_flag(env, "JENKINS_SSL_VERIFY", default=True),
            timeout=timeout,
            allow_writes=_flag(env, "JENKINS_ALLOW_WRITES", default=False),
            allow_tools=_csv(env.get("JENKINS_ALLOW_TOOLS")),
            block_tools=_csv(env.get("JENKINS_BLOCK_TOOLS")),
            host=env.get("KNOTLORE_BIND") or "127.0.0.1",
            port=_port(env),
        )


def _flag(env: Mapping[str, str], key: str, *, default: bool) -> bool:
    raw = (env.get(key) or "").strip().lower()
    if not raw:
        return default
    if raw in _TRUE:
        return True
    if raw in _FALSE:
        return False
    raise ConfigError(f"{key} must be true or false, got {raw!r}")


def _port(env: Mapping[str, str]) -> int:
    raw = env.get("KNOTLORE_MCP_PORT") or str(DEFAULT_PORT)
    try:
        port = int(raw)
    except ValueError:
        raise ConfigError(f"KNOTLORE_MCP_PORT must be a port number, got {raw!r}") from None
    if not 0 < port < 65536:
        raise ConfigError(f"KNOTLORE_MCP_PORT must be between 1 and 65535, got {port}")
    return port
