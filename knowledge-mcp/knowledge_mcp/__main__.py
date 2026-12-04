"""Entry point: `python -m knowledge_mcp` (or `knotlore-knowledge-mcp`)."""

from __future__ import annotations

import sys

from .graph import GraphReader
from .server import build_server
from .settings import Settings, SettingsError

_LOOPBACK = {"127.0.0.1", "localhost", "::1"}


def main() -> None:
    try:
        settings = Settings.from_env()
    except SettingsError as exc:
        sys.exit(f"knowledge-mcp: {exc}")
    if settings.bind not in _LOOPBACK:
        print(
            f"WARNING: listening on {settings.bind}. This server has no authentication; "
            "expose it only on a trusted network (ADR-0032).",
            file=sys.stderr,
        )
    graph = GraphReader.from_settings(settings)
    print(f"Knotlore knowledge MCP on http://{settings.bind}:{settings.port}/mcp (Neo4j {settings.neo4j_uri})")
    try:
        build_server(graph, settings).run(transport="streamable-http")
    finally:
        graph.close()


if __name__ == "__main__":
    main()
