# Knotlore knowledge MCP server (ADR-0038).
# Build from the repo root, since it needs kg-schema/ as well:
#   docker build -f knowledge-mcp/Dockerfile -t knotlore-knowledge-mcp .
FROM python:3.11-slim

WORKDIR /app
COPY kg-schema/ /app/kg-schema/
COPY knowledge-mcp/pyproject.toml /app/knowledge-mcp/pyproject.toml
COPY knowledge-mcp/knowledge_mcp/ /app/knowledge-mcp/knowledge_mcp/
RUN pip install --no-cache-dir /app/knowledge-mcp

# KNOTLORE_BIND stays 127.0.0.1 by default (ADR-0032), which is unreachable
# from outside the container: the compose file sets 0.0.0.0 and publishes
# the port on the host's loopback only (#35).
ENV KG_SCHEMA_DIR=/app/kg-schema \
    KNOTLORE_MCP_PORT=8765 \
    PYTHONUNBUFFERED=1
EXPOSE 8765
USER nobody
CMD ["python", "-m", "knowledge_mcp"]
