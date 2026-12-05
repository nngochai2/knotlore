"""All Oracle connectivity is mocked: no database or Instant Client needed."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from oracle_mcp.config import OracleConfig
from oracle_mcp.db import Oracle
from oracle_mcp.tools._base import ToolFailure

BASE_ENV = {
    "ORACLE_USER": "test_user",
    "ORACLE_PASSWORD": "test_pass",
    "ORACLE_SERVICE": "TEST",
    "ORACLE_HOST": "db.example.test",
    "ORACLE_MAX_ROWS": "50",
}


@pytest.fixture
def ora() -> Oracle:
    return Oracle(OracleConfig.from_env(BASE_ENV))


@pytest.fixture
def config(ora: Oracle) -> Callable[..., OracleConfig]:
    """Reconfigure for one test: config(ORACLE_DEFAULT_SCHEMA="X")."""

    def _set(**env: str) -> OracleConfig:
        ora.config = OracleConfig.from_env({**BASE_ENV, **env})
        return ora.config

    return _set


@pytest.fixture
def cursor(ora: Oracle) -> Iterator[MagicMock]:
    """A mock cursor behind a patched Oracle.conn()."""
    mock_cursor = MagicMock()
    mock_conn = MagicMock()
    mock_conn.cursor.return_value = mock_cursor
    with patch.object(ora, "conn") as mock_ctx:
        mock_ctx.return_value.__enter__.return_value = mock_conn
        mock_ctx.return_value.__exit__.return_value = False
        yield mock_cursor


@pytest.fixture
def run(ora: Oracle) -> Callable[..., str]:
    """Call a tool as the server would: a ToolFailure comes back as
    {"error": message} JSON, the shape NAA's tools returned."""

    def _run(fn: Callable[..., str], *args: Any, **kwargs: Any) -> str:
        try:
            return fn(ora, *args, **kwargs)
        except ToolFailure as exc:
            return json.dumps({"error": str(exc)})

    return _run
