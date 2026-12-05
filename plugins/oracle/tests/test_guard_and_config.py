"""SQL guard, schema helpers, configuration and connection helpers."""

from unittest.mock import MagicMock, patch

import oracledb
import pytest

from oracle_mcp import db
from oracle_mcp.config import ConfigError, OracleConfig
from oracle_mcp.guard import SchemaNotAllowed, guard, resolve_schema

from conftest import BASE_ENV

# ── SQL guard ─────────────────────────────────────────────────────────────────


def test_select_allowed():
    guard("SELECT * FROM dual")  # should not raise


@pytest.mark.parametrize(
    "sql",
    [
        "INSERT INTO t VALUES (1)",
        "UPDATE t SET x=1",
        "DELETE FROM t",
        "MERGE INTO t USING s ON (1=1)",
        "DROP TABLE t",
        "CREATE TABLE t (id NUMBER)",
        "ALTER TABLE t ADD col VARCHAR2(10)",
        "TRUNCATE TABLE t",
        "GRANT SELECT ON t TO user2",
        "EXEC my_proc",
        "BEGIN my_proc; END;",
        "COMMIT",
        "ROLLBACK",
        "  \n  DELETE FROM orders",  # leading whitespace
        "SELECT 1 FROM dual\nDELETE FROM t",  # mutating statement on a later line
    ],
)
def test_mutating_blocked(sql):
    with pytest.raises(ValueError, match="Only SELECT"):
        guard(sql)


# ── schema helpers ────────────────────────────────────────────────────────────


def test_resolve_schema_explicit(ora):
    assert resolve_schema(ora.config, "myschema") == "MYSCHEMA"


def test_resolve_schema_default(ora, config):
    config(ORACLE_DEFAULT_SCHEMA="sales")
    assert resolve_schema(ora.config, None) == "SALES"


def test_resolve_schema_falls_back_to_user(ora, config):
    config(ORACLE_DEFAULT_SCHEMA="", ORACLE_USER="reader")
    assert resolve_schema(ora.config, None) == "READER"


def test_resolve_schema_allows_any_schema_when_allowlist_empty(ora, config):
    config(ORACLE_ALLOWED_SCHEMAS="")
    assert resolve_schema(ora.config, "anything") == "ANYTHING"


def test_resolve_schema_accepts_allowed_schema_case_insensitively(ora, config):
    config(ORACLE_ALLOWED_SCHEMAS="sales, ref ,")
    assert resolve_schema(ora.config, "Ref") == "REF"


def test_resolve_schema_rejects_schema_outside_allowlist(ora, config):
    config(ORACLE_ALLOWED_SCHEMAS="SALES,REF")
    with pytest.raises(SchemaNotAllowed, match="Schema HR is not in ORACLE_ALLOWED_SCHEMAS"):
        resolve_schema(ora.config, "hr")


def test_resolve_schema_checks_default_schema_against_allowlist(ora, config):
    config(ORACLE_ALLOWED_SCHEMAS="SALES", ORACLE_DEFAULT_SCHEMA="HR")
    with pytest.raises(SchemaNotAllowed):
        resolve_schema(ora.config, None)


# ── config ────────────────────────────────────────────────────────────────────


def test_dsn_prefers_service(config):
    cfg = config(ORACLE_SERVICE="SVC", ORACLE_SID="SID")
    assert "SERVICE_NAME=SVC" in cfg.dsn()


def test_dsn_falls_back_to_sid(config):
    cfg = config(ORACLE_SERVICE="", ORACLE_SID="XE")
    assert "SID=XE" in cfg.dsn()


def test_from_env_reports_all_missing():
    with pytest.raises(ConfigError) as exc:
        OracleConfig.from_env({})
    assert "ORACLE_USER, ORACLE_PASSWORD, ORACLE_SERVICE or ORACLE_SID" in str(exc.value)


def test_from_env_defaults():
    cfg = OracleConfig.from_env({**BASE_ENV, "ORACLE_MAX_ROWS": ""})
    assert cfg.enable_execute_query is True
    assert cfg.max_rows == 200
    assert cfg.default_schema == "TEST_USER"
    assert cfg.thick_mode is False
    assert (cfg.host, cfg.port) == ("127.0.0.1", 8769)


@pytest.mark.parametrize("value", ["false", "FALSE", "0", "no", "off"])
def test_execute_query_can_be_disabled(config, value):
    assert config(ORACLE_ENABLE_EXECUTE_QUERY=value).enable_execute_query is False


@pytest.mark.parametrize(
    "env", [{"ORACLE_ENABLE_EXECUTE_QUERY": "maybe"}, {"ORACLE_MAX_ROWS": "lots"}, {"ORACLE_MAX_ROWS": "0"}]
)
def test_from_env_rejects_bad_values(env):
    with pytest.raises(ConfigError):
        OracleConfig.from_env({**BASE_ENV, **env})


def test_repr_hides_the_password(config):
    assert "test_pass" not in repr(config(ORACLE_PASSWORD="test_pass"))


def test_client_lib_dir_switches_to_thick_mode(config):
    assert config(ORACLE_CLIENT_LIB_DIR="/opt/oracle/ic").thick_mode is True


# ── db helpers ────────────────────────────────────────────────────────────────


def test_rows_lowercases_columns_and_defaults_to_max_rows(ora, config):
    config(ORACLE_MAX_ROWS="7")
    cur = MagicMock(description=[("ID",), ("NAME",)])
    cur.fetchmany.return_value = [(1, "a")]
    assert ora.rows(cur) == [{"id": 1, "name": "a"}]
    cur.fetchmany.assert_called_once_with(7)


def test_thin_mode_does_not_load_a_client(config):
    with patch.object(oracledb, "init_oracle_client") as init:
        db.init_driver(config(ORACLE_CLIENT_LIB_DIR=""))
    init.assert_not_called()


def test_init_driver_ignores_already_initialised(config):
    err = oracledb.ProgrammingError("DPY-2017: already initialized")
    with patch.object(oracledb, "init_oracle_client", side_effect=err) as init:
        db.init_driver(config(ORACLE_CLIENT_LIB_DIR="C:/ic"))
    init.assert_called_once_with(lib_dir="C:/ic")


def test_init_driver_reraises_other_errors(config):
    with patch.object(oracledb, "init_oracle_client", side_effect=oracledb.ProgrammingError("boom")):
        with pytest.raises(oracledb.ProgrammingError):
            db.init_driver(config(ORACLE_CLIENT_LIB_DIR="C:/ic"))


def test_conn_releases_connection_on_error(ora):
    pool = MagicMock()
    with patch.object(ora, "pool", return_value=pool):
        with pytest.raises(RuntimeError):
            with ora.conn():
                raise RuntimeError
    pool.release.assert_called_once_with(pool.acquire.return_value)
