-- ==============================================================================
-- db_setup.sql
-- Oracle: read-only user setup for the Knotlore Oracle MCP plugin
--
-- Run as DBA (SYSDBA or a privileged account).
-- Adjust schema names and tablespace to match your environment.
-- ==============================================================================


-- 1. Create the dedicated MCP read-only user
--    Use a strong password; it goes in the plugin's ORACLE_PASSWORD setting.
CREATE USER mcp_reader
    IDENTIFIED BY "change_me_to_strong_password"
    DEFAULT   TABLESPACE users
    TEMPORARY TABLESPACE temp
    PROFILE   default;

-- 2. Minimum session privileges
GRANT CREATE SESSION TO mcp_reader;

-- 3. Read access to target schemas
--    These grants are the ONLY real limit on what the MCP server can read.
--    execute_query runs arbitrary SELECTs, so ORACLE_ALLOWED_SCHEMAS cannot
--    stop it from reading anything this user has been granted.
--    Grant SELECT only on the schemas the MCP server should expose.
--
--    Per object:
-- GRANT SELECT ON [[SchemaName]].[[TableName]] TO mcp_reader;
-- GRANT SELECT ON [[SchemaName]].[[ViewName]]  TO mcp_reader;
--
--    Or every current table and view in one schema (re-run after adding objects):
-- BEGIN
--   FOR o IN (SELECT object_name FROM dba_objects
--             WHERE  owner = '[[SchemaName]]' AND object_type IN ('TABLE', 'VIEW'))
--   LOOP
--     EXECUTE IMMEDIATE 'GRANT SELECT ON "[[SchemaName]]"."' || o.object_name || '" TO mcp_reader';
--   END LOOP;
-- END;
-- /
--
--    Do NOT grant SELECT ANY TABLE: it exposes every schema in the database,
--    and nothing in the MCP server can narrow it back down.

-- 4. Data dictionary views (ALL_* views are accessible by default to
--    any user with CREATE SESSION, but make these explicit if your DBA
--    has locked down the data dictionary).
--    The following are READ by the MCP server:
--      ALL_OBJECTS, ALL_TAB_COLUMNS, ALL_COL_COMMENTS, ALL_TAB_COMMENTS,
--      ALL_VIEWS, ALL_SOURCE, ALL_DEPENDENCIES, ALL_CONSTRAINTS,
--      ALL_CONS_COLUMNS, ALL_INDEXES, ALL_IND_COLUMNS

-- 5. DBMS_METADATA (enables get_view_definition primary path)
--    The MCP server falls back to ALL_VIEWS.TEXT if this is denied,
--    but DBMS_METADATA produces cleaner, complete DDL.
GRANT EXECUTE ON DBMS_METADATA TO mcp_reader;

-- 6. Optional: restrict DBMS_METADATA to DDL only (defence in depth)
--    Oracle does not support fine-grained DBMS_METADATA roles natively,
--    but the MCP server only calls GET_DDL which is read-only by nature.

-- 7. Verify
SELECT username, account_status, profile
FROM   dba_users
WHERE  username = 'MCP_READER';

SELECT privilege FROM dba_sys_privs  WHERE grantee = 'MCP_READER';
SELECT privilege FROM dba_tab_privs  WHERE grantee = 'MCP_READER';
