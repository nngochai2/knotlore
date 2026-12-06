# Knotlore knowledge MCP server (ADR-0038).
# Build from the repo root, since it needs kg-schema/ as well:
#   docker build -f knowledge-mcp/Dockerfile -t knotlore-knowledge-mcp .

# --- the server and its dependencies, from uv.lock ---------------------------
# Locked the same way as the backend (#56). uv stays in this stage; the
# final image only gets the virtualenv.
FROM python:3.11-slim AS deps
COPY --from=ghcr.io/astral-sh/uv:0.11.7 /uv /bin/uv
ENV UV_PROJECT_ENVIRONMENT=/opt/venv UV_PYTHON_DOWNLOADS=never
WORKDIR /src/knowledge-mcp
# Dependencies first, so editing the source doesn't reinstall them.
# --locked fails the build if uv.lock is stale.
COPY knowledge-mcp/pyproject.toml knowledge-mcp/uv.lock ./
RUN uv sync --locked --no-dev --no-install-project --no-cache --compile-bytecode
# Unlike the backend, the server is a package: installed into the venv
# (not editable), so the final image needs no source tree.
COPY knowledge-mcp/knowledge_mcp/ ./knowledge_mcp/
RUN uv sync --locked --no-dev --no-editable --no-cache --compile-bytecode

# --- the server --------------------------------------------------------------
FROM python:3.11-slim

WORKDIR /app
# The venv first, so a kg-schema change doesn't recopy it.
COPY --from=deps /opt/venv /opt/venv
COPY kg-schema/ /app/kg-schema/

# KNOTLORE_BIND stays 127.0.0.1 by default (ADR-0032), which is unreachable
# from outside the container: the compose file sets 0.0.0.0 and publishes
# the port on the host's loopback only (#35).
ENV PATH=/opt/venv/bin:$PATH \
    KG_SCHEMA_DIR=/app/kg-schema \
    KNOTLORE_MCP_PORT=8765 \
    PYTHONUNBUFFERED=1
EXPOSE 8765
USER nobody
CMD ["python", "-m", "knowledge_mcp"]
