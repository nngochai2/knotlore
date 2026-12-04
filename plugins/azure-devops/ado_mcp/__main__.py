"""Entry point: `python -m ado_mcp` (or `knotlore-azure-devops-mcp`)."""

from __future__ import annotations

import logging
import sys

import uvicorn

from .config import AdoConfig, ConfigError
from .server import create_app

_LOOPBACK = {"127.0.0.1", "localhost", "::1"}


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    try:
        config = AdoConfig.from_env()  # fail fast on missing credentials
    except ConfigError as exc:
        sys.exit(f"azure-devops-mcp: {exc}")
    if config.host not in _LOOPBACK:
        print(
            f"WARNING: listening on {config.host}. This server has no authentication; "
            "expose it only on a trusted network (ADR-0032).",
            file=sys.stderr,
        )
    print(f"Knotlore Azure DevOps MCP on http://{config.host}:{config.port}/mcp (project {config.project})")
    uvicorn.run(create_app(config), host=config.host, port=config.port, log_level="warning")


if __name__ == "__main__":
    main()
