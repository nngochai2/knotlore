"""Tool behaviour with a mocked Oracle cursor."""

import asyncio
import json

import pytest

from oracle_mcp.db import Oracle
from oracle_mcp.server import build_server
from oracle_mcp.tools import metadata, query, source


def test_all_tools_registered_read_only(ora):
    tools = asyncio.run(build_server(ora).list_tools())
    assert {t.name for t in tools} == {
        "execute_query",
        "describe_object",
        "get_view_definition",
        "list_objects",
        "get_dependencies",
        "get_package_source",
        "get_constraints",
        "search_objects",
        "get_indexes",
        "get_invalid_objects",
    }
    assert all(t.annotations.readOnlyHint for t in tools)


def test_execute_query_is_not_registered_when_disabled(config):
    server = build_server(Oracle(config(ORACLE_ENABLE_EXECUTE_QUERY="false")))

    names = {t.name for t in asyncio.run(server.list_tools())}

    assert "execute_query" not in names
    assert len(names) == 9


# ── execute_query ─────────────────────────────────────────────────────────────


class TestExecuteQuery:
    def test_returns_rows(self, run, cursor):
        cursor.description = [("ID",), ("NAME",)]
        cursor.fetchmany.return_value = [(1, "Alpha"), (2, "Beta")]

        data = json.loads(run(query.execute_query, "SELECT id, name FROM t"))

        assert data["row_count"] == 2
        assert data["rows"][0]["name"] == "Alpha"

    def test_blocks_dml(self, run, cursor):
        data = json.loads(run(query.execute_query, "DELETE FROM orders"))
        assert "Only SELECT" in data["error"]
        cursor.execute.assert_not_called()

    def test_refuses_when_disabled(self, run, cursor, config):
        config(ORACLE_ENABLE_EXECUTE_QUERY="false")
        data = json.loads(run(query.execute_query, "SELECT 1 FROM dual"))
        assert "disabled" in data["error"]
        cursor.execute.assert_not_called()

    def test_caps_rows(self, run, cursor):
        """Request more rows than MAX_ROWS — should cap silently."""
        cursor.description = [("X",)]
        cursor.fetchmany.return_value = [(i,) for i in range(50)]

        data = json.loads(run(query.execute_query, "SELECT x FROM t", max_rows=9999))

        assert data["capped_at"] == 50
        cursor.fetchmany.assert_called_once_with(50)


# ── describe_object ───────────────────────────────────────────────────────────


class TestDescribeObject:
    def test_returns_columns(self, run, cursor):
        cursor.description = [
            ("COL_ID",),
            ("COLUMN_NAME",),
            ("DATA_TYPE",),
            ("NULLABLE",),
            ("DATA_DEFAULT",),
            ("COLUMN_COMMENT",),
        ]
        cursor.fetchmany.return_value = [(1, "ORDER_ID", "NUMBER(10)", "N", None, "PK")]
        cursor.fetchone.return_value = ("Order header table",)

        data = json.loads(run(metadata.describe_object, "order_header", schema="sales"))

        assert data["object"] == "SALES.ORDER_HEADER"
        assert data["comment"] == "Order header table"
        assert len(data["columns"]) == 1
        assert cursor.execute.call_args_list[0].kwargs == {
            "owner": "SALES",
            "name": "ORDER_HEADER",
        }

    def test_not_found(self, run, cursor):
        cursor.description = [("COL_ID",)]
        cursor.fetchmany.return_value = []
        cursor.fetchone.return_value = None

        data = json.loads(run(metadata.describe_object, "NO_SUCH_TABLE"))

        assert "not found" in data["error"]


# ── get_view_definition ───────────────────────────────────────────────────────


class TestGetViewDefinition:
    def test_prefers_dbms_metadata(self, run, cursor):
        cursor.fetchone.return_value = ("CREATE OR REPLACE VIEW X AS SELECT 1 FROM dual",)
        out = run(metadata.get_view_definition, "x", schema="s")
        assert out.startswith("CREATE OR REPLACE VIEW X")
        assert cursor.execute.call_count == 1

    def test_falls_back_to_all_views(self, run, cursor):
        import oracledb

        cursor.execute.side_effect = [oracledb.DatabaseError("no grant"), None]
        cursor.fetchone.return_value = ("SELECT 1 FROM dual",)

        out = run(metadata.get_view_definition, "v_x", schema="s")

        assert out.startswith("-- Source: ALL_VIEWS.TEXT")
        assert "CREATE OR REPLACE VIEW S.V_X AS\nSELECT 1 FROM dual" in out


# ── list_objects ──────────────────────────────────────────────────────────────


def test_list_objects_binds_filters(run, cursor):
    cursor.description = [("OBJECT_NAME",)]
    cursor.fetchmany.return_value = [("INV_HEADER",)]

    data = json.loads(run(metadata.list_objects, "s", object_type="view", name_filter="inv"))

    (sql,) = cursor.execute.call_args.args
    assert "object_type = :otype" in sql and "object_name LIKE :nfilter" in sql
    assert cursor.execute.call_args.kwargs == {"owner": "S", "otype": "VIEW", "nfilter": "%INV%"}
    assert data["count"] == 1


# ── get_dependencies ──────────────────────────────────────────────────────────


class TestGetDependencies:
    def test_both_directions(self, run, cursor):
        cursor.description = [("DEP_OWNER",), ("DEP_NAME",), ("DEP_TYPE",), ("DEPENDENCY_TYPE",)]
        cursor.fetchmany.side_effect = [
            [("SALES", "BASE_TABLE", "TABLE", "HARD")],
            [("SALES", "REPORT_VIEW", "VIEW", "HARD")],
        ]

        data = json.loads(run(source.get_dependencies, "V_ORDERS", schema="SALES"))

        assert data["depends_on"][0]["dep_name"] == "BASE_TABLE"
        assert data["used_by"][0]["dep_name"] == "REPORT_VIEW"

    def test_downstream_only(self, run, cursor):
        cursor.description = [("DEP_NAME",)]
        cursor.fetchmany.return_value = []

        data = json.loads(run(source.get_dependencies, "t", direction="DOWNSTREAM"))

        assert "used_by" in data and "depends_on" not in data


# ── get_package_source ────────────────────────────────────────────────────────


class TestGetPackageSource:
    def test_package_spec_only(self, run, cursor):
        cursor.fetchone.return_value = ("PACKAGE",)
        cursor.fetchall.return_value = [("PACKAGE p IS\n",), ("END;\n",)]

        data = json.loads(run(source.get_package_source, "p", part="spec"))

        assert data["type"] == "PACKAGE"
        assert data["source"] == {"PACKAGE": "PACKAGE p IS\nEND;\n"}

    def test_missing_object(self, run, cursor):
        cursor.fetchone.return_value = None
        data = json.loads(run(source.get_package_source, "nope"))
        assert "No PL/SQL object named" in data["error"]


# ── search_objects ────────────────────────────────────────────────────────────


class TestSearchObjects:
    def test_finds_objects_and_columns(self, run, cursor):
        cursor.description = [("A",), ("B",), ("C",), ("D",), ("E",)]
        cursor.fetchmany.side_effect = [
            [("SALES", "V_TAX_EXEMPT", "VIEW", "VALID", "2024-01-01")],
            [("SALES", "ORDER_LINES", "TAX_EXEMPT_FLAG", "VARCHAR2", "Y")],
        ]

        data = json.loads(run(source.search_objects, "TAX", schema="SALES"))

        assert data["keyword"] == "TAX"
        assert data["total_hits"] == 2
        assert set(data["results"]) == {"objects_by_name", "columns_by_name"}

    def test_include_source_adds_third_query(self, run, cursor):
        cursor.description = [("A",)]
        cursor.fetchmany.return_value = []

        data = json.loads(run(source.search_objects, "tax", include_source=True))

        assert "source_references" in data["results"]
        assert cursor.execute.call_count == 3
        assert cursor.execute.call_args.kwargs == {"kw": "%TAX%", "owner": "TEST_USER"}

    def test_schema_is_bound_not_interpolated(self, run, cursor, config):
        config(ORACLE_ALLOWED_SCHEMAS="")
        cursor.description = [("A",)]
        cursor.fetchmany.return_value = []
        evil = "X' OR '1'='1"

        run(source.search_objects, "tax", schema=evil)

        for call in cursor.execute.call_args_list:
            sql = call.args[0]
            assert evil.upper() not in sql
            assert "owner = :owner" in sql
            assert call.kwargs["owner"] == evil.upper()


# ── ORACLE_ALLOWED_SCHEMAS enforcement ───────────────────────────────────────────────

SCHEMA_TOOLS = {
    "describe_object": lambda run, s: run(metadata.describe_object, "t", schema=s),
    "get_view_definition": lambda run, s: run(metadata.get_view_definition, "v", schema=s),
    "list_objects": lambda run, s: run(metadata.list_objects, schema=s),
    "get_constraints": lambda run, s: run(metadata.get_constraints, "t", schema=s),
    "get_indexes": lambda run, s: run(metadata.get_indexes, "t", schema=s),
    "get_dependencies": lambda run, s: run(source.get_dependencies, "p", schema=s),
    "get_package_source": lambda run, s: run(source.get_package_source, "p", schema=s),
    "search_objects": lambda run, s: run(source.search_objects, "tax", schema=s),
    "get_invalid_objects": lambda run, s: run(source.get_invalid_objects, schema=s),
}


@pytest.mark.parametrize("tool", SCHEMA_TOOLS)
def test_tools_reject_schema_outside_allowlist(run, tool, cursor, config):
    config(ORACLE_ALLOWED_SCHEMAS="SALES")

    data = json.loads(SCHEMA_TOOLS[tool](run, "hr"))

    assert data["error"].startswith("Schema HR is not in ORACLE_ALLOWED_SCHEMAS")
    cursor.execute.assert_not_called()


@pytest.mark.parametrize("tool", SCHEMA_TOOLS)
def test_tools_accept_schema_inside_allowlist(run, tool, cursor, config):
    config(ORACLE_ALLOWED_SCHEMAS="SALES")
    cursor.description = [("A",)]
    cursor.fetchmany.return_value = []
    cursor.fetchall.return_value = []
    cursor.fetchone.return_value = None

    raw = SCHEMA_TOOLS[tool](run, "sales")

    assert "ORACLE_ALLOWED_SCHEMAS" not in raw
    cursor.execute.assert_called()


# ── get_invalid_objects ───────────────────────────────────────────────────────


def test_get_invalid_objects(run, cursor):
    cursor.description = [("OBJECT_NAME",), ("OBJECT_TYPE",)]
    cursor.fetchmany.return_value = [("P_BROKEN", "PROCEDURE")]

    data = json.loads(run(source.get_invalid_objects, "s"))

    assert data == {
        "schema": "S",
        "invalid_count": 1,
        "objects": [{"object_name": "P_BROKEN", "object_type": "PROCEDURE"}],
    }


def test_database_errors_are_reported_not_raised(run, cursor):
    import oracledb

    cursor.execute.side_effect = oracledb.DatabaseError("ORA-00942: table or view does not exist")
    data = json.loads(run(metadata.get_indexes, "t"))
    assert data["error"].startswith("Oracle error: ORA-00942")
