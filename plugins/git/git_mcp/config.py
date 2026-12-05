"""Git MCP configuration, read once from the environment.

Knotlore's backend passes the plugin's credentials (`<data dir>/plugins/
git.env`) as environment variables, plus `KNOTLORE_BIND` and
`KNOTLORE_MCP_PORT` (ADR-0039). Run by hand, export them yourself.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Literal

DEFAULT_PORT = 8767
_FALSE = {"false", "0", "no", "off"}
_TRUE = {"true", "1", "yes", "on"}

ProviderName = Literal["gitlab", "github"]


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class GitConfig:
    provider: ProviderName
    token: str = field(repr=False)
    default_repo: str | None = None
    gitlab_url: str = "https://gitlab.com"
    ssl_verify: bool = True
    allow_writes: bool = False
    host: str = "127.0.0.1"
    port: int = DEFAULT_PORT

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> GitConfig:
        env = os.environ if env is None else env
        raw_provider = (env.get("GIT_PROVIDER") or "").strip().lower()
        provider: ProviderName
        if raw_provider == "gitlab":
            provider, token_key, repo_key = "gitlab", "GITLAB_TOKEN", "GITLAB_PROJECT_ID"
        elif raw_provider == "github":
            provider, token_key, repo_key = "github", "GITHUB_TOKEN", "GITHUB_REPO"
        else:
            raise ConfigError(f"GIT_PROVIDER must be 'gitlab' or 'github', got {raw_provider or 'nothing'!r}")
        token = env.get(token_key)
        if not token:
            raise ConfigError(f"missing required environment variable: {token_key}")

        return cls(
            provider=provider,
            token=token,
            default_repo=env.get(repo_key) or None,
            gitlab_url=(env.get("GITLAB_URL") or "https://gitlab.com").rstrip("/"),
            ssl_verify=_flag(env, "GITLAB_SSL_VERIFY", default=True),
            allow_writes=_flag(env, "GIT_ALLOW_WRITES", default=False),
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
