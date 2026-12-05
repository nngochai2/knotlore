"""Entry point: `python -m oracle_mcp` (or `knotlore-oracle-mcp`)."""

from __future__ import annotations

import logging
import sys

import oracledb
import uvicorn

from .config import ConfigError, OracleConfig
from .db import Oracle, init_driver
from .server import create_app

_LOOPBACK = {"127.0.0.1", "localhost", "::1"}


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    try:
        config = OracleConfig.from_env()  # fail fast on missing connection settings
    except ConfigError as exc:
        sys.exit(f"oracle-mcp: {exc}")
    ora = Oracle(config)
    try:
        init_driver(config)
        # Connect once at startup: wrong credentials or DSN fail here, not on the first tool call.
        with ora.conn():
            pass
    except oracledb.Error as exc:
        hint = "" if config.thick_mode else " (Oracle 11g needs thick mode: set ORACLE_CLIENT_LIB_DIR to an Instant Client)"
        sys.exit(f"oracle-mcp: cannot connect to Oracle at {config.dsn()}: {exc}{hint}")
    if config.host not in _LOOPBACK:
        print(
            f"WARNING: listening on {config.host}. This server has no authentication: anyone who can "
            f"reach it reads Oracle as {config.user}. Expose it only on a trusted network (ADR-0032).",
            file=sys.stderr,
        )
    mode = "thick" if config.thick_mode else "thin"
    print(f"Knotlore Oracle MCP on http://{config.host}:{config.port}/mcp ({config.user}@{config.dsn()}, {mode} mode)")
    try:
        uvicorn.run(create_app(ora), host=config.host, port=config.port, log_level="warning")
    finally:
        ora.close()


if __name__ == "__main__":
    main()
