"""Entry point: `python -m jenkins_mcp` (or `knotlore-jenkins-mcp`)."""

from __future__ import annotations

import logging
import sys

import uvicorn

from .config import ConfigError, JenkinsConfig
from .server import create_app

_LOOPBACK = {"127.0.0.1", "localhost", "::1"}


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    try:
        config = JenkinsConfig.from_env()  # fail fast on a missing JENKINS_URL
    except ConfigError as exc:
        sys.exit(f"jenkins-mcp: {exc}")
    if config.host not in _LOOPBACK:
        print(
            f"WARNING: listening on {config.host}. Callers need their own Jenkins credentials, but the "
            "server itself has no access control; expose it only on a trusted network (ADR-0032).",
            file=sys.stderr,
        )
    writes = "write tools ON (JENKINS_ALLOW_WRITES)" if config.allow_writes else "read-only"
    print(f"Knotlore Jenkins MCP on http://{config.host}:{config.port}/mcp ({config.url}, {writes})")
    uvicorn.run(create_app(config), host=config.host, port=config.port, log_level="warning")


if __name__ == "__main__":
    main()
