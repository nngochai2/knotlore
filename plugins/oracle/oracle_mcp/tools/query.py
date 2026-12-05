"""Ad-hoc read-only query tool."""

from __future__ import annotations

import oracledb

from ..db import Oracle
from ..guard import guard
from ._base import ToolFailure, to_json


def execute_query(ora: Oracle, sql: str, max_rows: int | None = None) -> str:
    """
    Execute an ad-hoc read-only SELECT against Oracle.

    Results are capped at max_rows (default and hard ceiling: ORACLE_MAX_ROWS).
    DML, DDL, transaction control and SELECT ... FOR UPDATE are blocked, and
    the query runs in a read-only transaction.

    Use for:
    - Spot-checking view output before relying on it in code
    - Verifying that a WHERE clause matches expected rows
    - Investigating data quality issues
    """
    if not ora.config.enable_execute_query:
        raise ToolFailure("execute_query is disabled on this server (ORACLE_ENABLE_EXECUTE_QUERY=false).")
    try:
        statement = guard(sql)
    except ValueError as exc:
        raise ToolFailure(str(exc)) from exc
    if max_rows is not None and max_rows < 1:
        raise ToolFailure("max_rows must be at least 1.")
    cap = min(max_rows or ora.config.max_rows, ora.config.max_rows)
    try:
        with ora.conn() as conn:
            try:
                conn.rollback()  # SET TRANSACTION must start a fresh transaction
                cur = conn.cursor()
                # Oracle refuses any change inside a read-only transaction.
                cur.execute("SET TRANSACTION READ ONLY")
                cur.execute(statement)
                rows = ora.rows(cur, cap)
            finally:
                conn.rollback()  # end the read-only transaction
    except oracledb.DatabaseError as exc:
        raise ToolFailure(f"Oracle error: {exc}") from exc
    return to_json({"row_count": len(rows), "capped_at": cap, "rows": rows})
