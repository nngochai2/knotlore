"""Azure DevOps MCP configuration, read once from the environment.

Knotlore's backend passes the plugin's credentials (`<data dir>/plugins/
azure-devops.env`) as environment variables, plus `KNOTLORE_BIND` and
`KNOTLORE_MCP_PORT` (ADR-0039). Run by hand, export them yourself.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, field

REQUIRED_VARS = ("ADO_BASE_URL", "ADO_PROJECT", "ADO_USERNAME", "ADO_PASSWORD")
DEFAULT_PORT = 8766


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class AdoConfig:
    base_url: str
    project: str
    username: str
    password: str = field(repr=False)
    api_version: str = "5.0"
    host: str = "127.0.0.1"
    port: int = DEFAULT_PORT

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> AdoConfig:
        env = os.environ if env is None else env
        missing = [k for k in REQUIRED_VARS if not env.get(k)]
        if missing:
            raise ConfigError(f"missing required environment variables: {', '.join(missing)}")
        raw_port = env.get("KNOTLORE_MCP_PORT") or str(DEFAULT_PORT)
        try:
            port = int(raw_port)
        except ValueError:
            raise ConfigError(f"KNOTLORE_MCP_PORT must be a port number, got {raw_port!r}") from None
        if not 0 < port < 65536:
            raise ConfigError(f"KNOTLORE_MCP_PORT must be between 1 and 65535, got {port}")
        return cls(
            base_url=env["ADO_BASE_URL"].rstrip("/"),
            project=env["ADO_PROJECT"],
            username=env["ADO_USERNAME"],
            password=env["ADO_PASSWORD"],
            api_version=env.get("ADO_API_VERSION") or "5.0",
            host=env.get("KNOTLORE_BIND") or "127.0.0.1",
            port=port,
        )
