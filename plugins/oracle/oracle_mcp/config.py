"""Oracle MCP configuration, read once from the environment.

Knotlore's backend passes the plugin's settings (`<data dir>/plugins/
oracle.env`) as environment variables, plus `KNOTLORE_BIND` and
`KNOTLORE_MCP_PORT` (ADR-0039).
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass

import oracledb

DEFAULT_PORT = 8769
_FALSE = {"false", "0", "no", "off"}
_TRUE = {"true", "1", "yes", "on"}


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class OracleConfig:
    user: str
    password: str
    service: str = ""  # preferred, e.g. "ORCLPDB1"
    sid: str = ""  # fallback, e.g. "XE"
    db_host: str = "localhost"
    db_port: int = 1521
    # Instant Client directory. Set: thick mode (needed for Oracle 11g).
    # Blank: thin mode, pure Python, Oracle 12.1 and later.
    client_lib_dir: str = ""
    default_schema: str = ""
    # Scopes the metadata tools only; not a security boundary (the DB
    # user's grants are; see sql/db_setup.sql).
    allowed_schemas: tuple[str, ...] = ()
    enable_execute_query: bool = True
    max_rows: int = 200
    host: str = "127.0.0.1"
    port: int = DEFAULT_PORT

    def __repr__(self) -> str:
        return f"OracleConfig(user={self.user!r}, dsn={self.dsn()!r}, password=***)"

    @property
    def thick_mode(self) -> bool:
        return bool(self.client_lib_dir)

    def dsn(self) -> str:
        if self.service:
            return str(oracledb.makedsn(self.db_host, self.db_port, service_name=self.service))
        return str(oracledb.makedsn(self.db_host, self.db_port, sid=self.sid))

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> OracleConfig:
        env = os.environ if env is None else env

        def get(key: str) -> str:
            return (env.get(key) or "").strip()

        user = get("ORACLE_USER")
        missing = [key for key in ("ORACLE_USER", "ORACLE_PASSWORD") if not get(key)]
        if not get("ORACLE_SERVICE") and not get("ORACLE_SID"):
            missing.append("ORACLE_SERVICE or ORACLE_SID")
        if missing:
            raise ConfigError(f"missing required environment variables: {', '.join(missing)}")
        return cls(
            user=user,
            password=env.get("ORACLE_PASSWORD", ""),
            service=get("ORACLE_SERVICE"),
            sid=get("ORACLE_SID"),
            db_host=get("ORACLE_HOST") or "localhost",
            db_port=_int(env, "ORACLE_PORT", 1521),
            client_lib_dir=get("ORACLE_CLIENT_LIB_DIR"),
            default_schema=(get("ORACLE_DEFAULT_SCHEMA") or user).upper(),
            allowed_schemas=tuple(
                part.strip().upper() for part in get("ORACLE_ALLOWED_SCHEMAS").split(",") if part.strip()
            ),
            enable_execute_query=_flag(env, "ORACLE_ENABLE_EXECUTE_QUERY", default=True),
            max_rows=_int(env, "ORACLE_MAX_ROWS", 200),
            host=get("KNOTLORE_BIND") or "127.0.0.1",
            port=_int(env, "KNOTLORE_MCP_PORT", DEFAULT_PORT),
        )


def _flag(env: Mapping[str, str], key: str, *, default: bool) -> bool:
    raw = (env.get(key) or "").strip().lower()
    if not raw:
        return default
    if raw in _TRUE:
        return True
    if raw in _FALSE:
        return False
    raise ConfigError(f"{key} must be true or false, got {raw!r}")


def _int(env: Mapping[str, str], key: str, default: int) -> int:
    raw = (env.get(key) or "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        raise ConfigError(f"{key} must be a whole number, got {raw!r}") from None
    if value < 1:
        raise ConfigError(f"{key} must be at least 1, got {value}")
    return value
