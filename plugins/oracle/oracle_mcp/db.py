"""Oracle driver mode, connection pool and result helpers."""

from __future__ import annotations

import logging
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import oracledb

from .config import OracleConfig

logger = logging.getLogger("oracle-mcp")

# A slow query can't hold one of the pool's 5 connections for longer.
CALL_TIMEOUT_MS = 60_000
POOL_WAIT_TIMEOUT_MS = 30_000


def init_driver(config: OracleConfig) -> None:
    """Thin mode (pure Python, Oracle 12.1+) unless ORACLE_CLIENT_LIB_DIR is
    set; then thick mode with that Instant Client, which Oracle 11g needs."""
    if not config.thick_mode:
        logger.info("Oracle thin mode")
        return
    try:
        oracledb.init_oracle_client(lib_dir=config.client_lib_dir)
        logger.info("Oracle thick mode, client lib: %s", config.client_lib_dir)
    except oracledb.ProgrammingError as exc:
        if "already" not in str(exc).lower():
            raise
        logger.debug("Oracle client already initialised: %s", exc)


class Oracle:
    """The database the tools read: a lazily created pool of connections as
    the configured (read-only) user."""

    def __init__(self, config: OracleConfig) -> None:
        self.config = config
        self._pool: oracledb.ConnectionPool | None = None
        self._pool_lock = threading.Lock()  # tools run in worker threads

    def pool(self) -> oracledb.ConnectionPool:
        with self._pool_lock:
            return self._create_pool()

    def _create_pool(self) -> oracledb.ConnectionPool:
        if self._pool is None:
            self._pool = oracledb.create_pool(
                user=self.config.user,
                password=self.config.password,
                dsn=self.config.dsn(),
                min=1,
                max=5,
                increment=1,
                getmode=oracledb.POOL_GETMODE_TIMEDWAIT,
                wait_timeout=POOL_WAIT_TIMEOUT_MS,
                timeout=30,
            )
            logger.info("Connection pool created: %s@%s", self.config.user, self.config.dsn())
        return self._pool

    @contextmanager
    def conn(self) -> Iterator[oracledb.Connection]:
        """Borrow a connection from the pool; return it on exit."""
        pool = self.pool()
        connection = pool.acquire()
        connection.call_timeout = CALL_TIMEOUT_MS
        try:
            yield connection
        finally:
            pool.release(connection)

    def rows(self, cursor: Any, limit: int | None = None) -> list[dict[str, Any]]:
        if cursor.description is None:  # the statement returned no result set
            return []
        cols = [d[0].lower() for d in cursor.description]
        return [dict(zip(cols, row, strict=False)) for row in cursor.fetchmany(limit or self.config.max_rows)]

    def close(self) -> None:
        if self._pool is not None:
            self._pool.close(force=True)
            self._pool = None


def long_to_str(cursor: Any, name: str, default_type: Any, size: int, precision: int, scale: int) -> Any:
    """Output type handler: read LONG columns as str (up to 32 767 chars).
    Oracle 11g stores ALL_VIEWS.TEXT as LONG."""
    if default_type == oracledb.DB_TYPE_LONG:
        return cursor.var(str, 32_767, cursor.arraysize)
    return None
