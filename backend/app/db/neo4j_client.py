"""The one door to Neo4j (spec §6.5). All Cypher goes through this module —
sinks and API modules call it; nothing else may import the `neo4j` driver
(enforced by tests/test_neo4j_client.py's repo-wide scan).

Credentials come from the environment (NEO4J_URI / NEO4J_USER /
NEO4J_PASSWORD) and are never hardcoded — see spec §3's security invariant.
"""

from __future__ import annotations

import os
import threading

from neo4j import Driver, GraphDatabase
from neo4j.exceptions import AuthError, ServiceUnavailable

# Raised when the database can't be reached or won't let us in. Named here so
# callers can handle it without importing the driver.
UNAVAILABLE_ERRORS: tuple[type[Exception], ...] = (ServiceUnavailable, AuthError)

_driver: Driver | None = None
# The startup upgrade, jobs and requests ask from their own threads.
_lock = threading.Lock()


def get_driver() -> Driver:
    """Return the process-wide bolt driver, creating it on first use."""
    global _driver
    with _lock:
        if _driver is None:
            uri = os.environ["NEO4J_URI"]
            user = os.environ["NEO4J_USER"]
            password = os.environ["NEO4J_PASSWORD"]
            _driver = GraphDatabase.driver(uri, auth=(user, password))
        return _driver


def graph_address() -> str | None:
    """Which graph the environment names, or None if unset. It holds no
    credentials: the driver rejects a URI with any in it."""
    return os.environ.get("NEO4J_URI") or None


def close_driver() -> None:
    """Close and discard the process-wide driver, if one was created."""
    global _driver
    if _driver is not None:
        _driver.close()
        _driver = None
