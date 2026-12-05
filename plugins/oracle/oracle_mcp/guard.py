"""Read-only enforcement for execute_query, and the schema helper.

Three layers, weakest first: this guard (one SELECT, checked with comments
stripped); the read-only transaction execute_query runs in
(`tools/query.py`); and the one that really counts, the database user's own
grants (`sql/db_setup.sql`).
"""

from __future__ import annotations

import re

from .config import OracleConfig
from .errors import ToolFailure

_MUTATING = re.compile(
    r"""
    ^\s*(
        INSERT | UPDATE | DELETE | MERGE   |   # DML
        DROP   | CREATE | ALTER  | TRUNCATE|   # DDL
        GRANT  | REVOKE                    |   # DCL
        EXEC   | EXECUTE | BEGIN | CALL    |   # PL/SQL execution
        COMMIT | ROLLBACK | SAVEPOINT      |   # TCL
        LOCK   | DECLARE                       # table locks, PL/SQL blocks
    )\b
    """,
    re.IGNORECASE | re.VERBOSE | re.MULTILINE,
)
_FOR_UPDATE = re.compile(r"\bFOR\s+UPDATE\b", re.IGNORECASE)
# Oracle 12c+ inline PL/SQL (`WITH FUNCTION ...`) can run an autonomous
# transaction, which the read-only transaction does not cover.
_INLINE_PLSQL = re.compile(r"\bWITH\s+(FUNCTION|PROCEDURE)\b", re.IGNORECASE)
_COMMENTS = re.compile(r"/\*.*?\*/|--[^\n]*", re.DOTALL)
_READ_START = re.compile(r"\s*(SELECT|WITH)\b", re.IGNORECASE)
_ONLY_SELECT = (
    "Only SELECT statements are permitted through this MCP server.  "
    "DML, DDL, DCL, and transaction control are blocked."
)


def guard(sql: str) -> str:
    """The statement to run: `sql` without a trailing semicolon. Raises
    ValueError unless it is a single SELECT (or WITH ... SELECT), checked
    with comments stripped so a leading comment can't hide a keyword. The
    blocklists are also run on the raw text, in case a string literal made
    the comment stripping drop too much."""
    statement = sql.strip().rstrip(";").rstrip()
    bare = _COMMENTS.sub(" ", statement)
    if not _READ_START.match(bare) or _MUTATING.search(bare) or _MUTATING.search(statement):
        raise ValueError(_ONLY_SELECT)
    if _FOR_UPDATE.search(bare) or _FOR_UPDATE.search(statement):
        raise ValueError("SELECT ... FOR UPDATE locks rows; it is not permitted through this MCP server.")
    if _INLINE_PLSQL.search(bare) or _INLINE_PLSQL.search(statement):
        raise ValueError("Inline PL/SQL (WITH FUNCTION / PROCEDURE) is not permitted through this MCP server.")
    return statement


class SchemaNotAllowed(ToolFailure, ValueError):
    """The requested schema is outside ORACLE_ALLOWED_SCHEMAS."""


def resolve_schema(config: OracleConfig, schema: str | None) -> str:
    """Upper-cased owner to query: the given schema, else
    ORACLE_DEFAULT_SCHEMA, else ORACLE_USER. Raises SchemaNotAllowed when
    ORACLE_ALLOWED_SCHEMAS is set and the schema is not in it.

    The allowlist only scopes the metadata tools. It is not a security
    boundary: execute_query runs arbitrary SELECTs, so the DB user's grants
    are what really limit access (see sql/db_setup.sql).
    """
    owner = (schema or config.default_schema or config.user).upper()
    if config.allowed_schemas and owner not in config.allowed_schemas:
        raise SchemaNotAllowed(
            f"Schema {owner} is not in ORACLE_ALLOWED_SCHEMAS ({', '.join(config.allowed_schemas)})."
        )
    return owner
