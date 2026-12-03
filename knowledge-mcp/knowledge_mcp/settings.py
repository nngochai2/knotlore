"""Settings, read once from the environment (ADR-0032, ADR-0038).

`KNOTLORE_BIND` defaults to `127.0.0.1`: exposing the server to a network
is an explicit opt-in, because it has no authentication.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, field


class SettingsError(ValueError):
    pass


@dataclass(frozen=True)
class Settings:
    bind: str = "127.0.0.1"
    port: int = 8765
    neo4j_uri: str = "bolt://localhost:7687"
    neo4j_user: str = "neo4j"
    neo4j_password: str = field(default="", repr=False)

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Settings:
        env = os.environ if env is None else env
        raw_port = env.get("KNOTLORE_MCP_PORT")
        port = cls.port
        if raw_port is not None:
            try:
                port = int(raw_port)
            except ValueError:
                raise SettingsError(f"KNOTLORE_MCP_PORT must be a port number, got {raw_port!r}") from None
            if not 0 < port < 65536:
                raise SettingsError(f"KNOTLORE_MCP_PORT must be between 1 and 65535, got {port}")
        return cls(
            bind=env.get("KNOTLORE_BIND") or cls.bind,
            port=port,
            neo4j_uri=env.get("NEO4J_URI") or cls.neo4j_uri,
            neo4j_user=env.get("NEO4J_USER") or cls.neo4j_user,
            neo4j_password=env.get("NEO4J_PASSWORD", ""),
        )
