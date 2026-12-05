"""execute_query's read-only layers beyond NAA's keyword guard (ADR-0041,
decision Q14 on #46)."""

from __future__ import annotations

import json
from unittest.mock import call

import pytest

from oracle_mcp.tools import query


def test_the_query_runs_inside_a_read_only_transaction(ora, cursor, run):
    cursor.description = [("X",)]
    cursor.fetchmany.return_value = [(1,)]

    data = json.loads(run(query.execute_query, "SELECT x FROM t"))

    assert data["row_count"] == 1
    assert cursor.execute.call_args_list == [call("SET TRANSACTION READ ONLY"), call("SELECT x FROM t")]
    # Rolled back before (SET TRANSACTION must start a transaction) and after.
    assert ora.conn.return_value.__enter__.return_value.rollback.call_count == 2


def test_the_transaction_is_ended_even_when_the_query_fails(ora, cursor, run):
    import oracledb

    cursor.execute.side_effect = [None, oracledb.DatabaseError("ORA-01456: may not perform insert operation")]

    data = json.loads(run(query.execute_query, "SELECT x FROM t"))

    assert data["error"].startswith("Oracle error: ORA-01456")
    assert ora.conn.return_value.__enter__.return_value.rollback.call_count == 2


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM orders FOR UPDATE",
        "select * from orders\nfor   update nowait",
        "LOCK TABLE orders IN EXCLUSIVE MODE",
        "DECLARE x NUMBER; BEGIN NULL; END;",
        "/**/CREATE TABLE t (id NUMBER)",
        "/* note */ ALTER SESSION SET CURRENT_SCHEMA = hr",
        "-- just a comment\nBEGIN COMMIT; END;",
        "WITH FUNCTION f RETURN NUMBER IS BEGIN RETURN 1; END; SELECT f FROM dual",
        "SHOW TABLES",
    ],
)
def test_locking_and_plsql_statements_are_refused(cursor, run, sql):
    data = json.loads(run(query.execute_query, sql))

    assert "error" in data
    cursor.execute.assert_not_called()


def test_a_trailing_semicolon_and_leading_comment_are_fine(cursor, run):
    cursor.description = [("N",)]
    cursor.fetchmany.return_value = [(1,)]

    data = json.loads(run(query.execute_query, "-- count\nSELECT 1 n FROM dual;"))

    assert data["rows"] == [{"n": 1}]
    assert cursor.execute.call_args_list[-1] == call("-- count\nSELECT 1 n FROM dual")


def test_max_rows_must_be_positive(cursor, run):
    data = json.loads(run(query.execute_query, "SELECT 1 FROM dual", max_rows=-1))

    assert "max_rows" in data["error"]
    cursor.execute.assert_not_called()
