# Azure DevOps MCP plugin

Live, read-only access to an on-premises Azure DevOps Server for an AI assistant (see `plugin.yml`).

## Credentials: values here, names in the source config

This plugin's **credentials form** (MCP / Plugins page) takes the real values: the collection URL, project, username and password. Knotlore stores them outside the repository, in `<KNOTLORE_DATA_DIR>/plugins/azure-devops.env`, and passes them to this server as `ADO_BASE_URL`, `ADO_PROJECT`, `ADO_USERNAME` and `ADO_PASSWORD` (ADR-0039). The password is never shown again, only whether it is set.

The Azure DevOps **source** that ingests work items into the graph is different: its config on the Rules page holds only the *names* of environment variables on the backend (`username_env: ADO_USERNAME`), and the values go in the backend's `.env` (ADR-0037). The two don't share credentials. See "Azure DevOps credentials" in the top-level README.

- Write the username as `DOMAIN\user` or `user@domain`. NTLM does not understand `DOMAIN/user`.
- Running the server by hand, single-quote a value with a backslash: `export ADO_USERNAME='DOMAIN\jane'`. Unquoted, the shell drops the backslash.
