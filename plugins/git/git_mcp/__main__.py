"""Entry point: `python -m git_mcp` (or `knotlore-git-mcp`)."""

from __future__ import annotations

import logging
import sys

import uvicorn

from .config import ConfigError, GitConfig
from .server import create_app

_LOOPBACK = {"127.0.0.1", "localhost", "::1"}


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    try:
        config = GitConfig.from_env()  # fail fast on missing credentials
    except ConfigError as exc:
        sys.exit(f"git-mcp: {exc}")
    if config.host not in _LOOPBACK:
        print(
            f"WARNING: listening on {config.host}. This server has no authentication; "
            "expose it only on a trusted network (ADR-0032).",
            file=sys.stderr,
        )
    writes = "write tools ON (GIT_ALLOW_WRITES)" if config.allow_writes else "read-only"
    print(f"Knotlore Git MCP on http://{config.host}:{config.port}/mcp ({config.provider}, {writes})")
    uvicorn.run(create_app(config), host=config.host, port=config.port, log_level="warning")


if __name__ == "__main__":
    main()
