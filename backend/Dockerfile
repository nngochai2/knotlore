# Knotlore backend + built UI, one service (ADR-0033, ADR-0040).
# Build from the repo root, since it needs frontend/, kg-schema/, the
# plugin manifests and the sample project as well:
#   docker build -f backend/Dockerfile -t knotlore-backend .

# --- the UI -----------------------------------------------------------------
FROM node:22-slim AS frontend
WORKDIR /src/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# --- the backend's dependencies, from uv.lock (#56) -------------------------
# uv stays in this stage: the final image has no plugin runtimes (ADR-0039).
FROM python:3.11-slim AS deps
COPY --from=ghcr.io/astral-sh/uv:0.11.7 /uv /bin/uv
WORKDIR /src/backend
COPY backend/pyproject.toml backend/uv.lock ./
# --locked fails the build if uv.lock is stale. The project itself isn't
# installed: the backend runs from source (below).
RUN UV_PROJECT_ENVIRONMENT=/opt/venv UV_PYTHON_DOWNLOADS=never \
    uv sync --locked --no-dev --no-install-project --no-cache --compile-bytecode

# --- the backend ------------------------------------------------------------
FROM python:3.11-slim

# The repo's layout is kept under /app: plugin discovery and the manifest
# schema are found relative to the repo root (app/plugins/manifest.py), and
# `kg-schema` is imported from the root, so the backend runs from source
# rather than as an installed package.
WORKDIR /app/backend

# Dependencies first, so editing the source doesn't reinstall them.
COPY --from=deps /opt/venv /opt/venv

COPY kg-schema/ /app/kg-schema/
COPY plugins/ /app/plugins/
COPY knowledge-mcp/plugin.yml /app/knowledge-mcp/plugin.yml
COPY backend/app/ ./app/
COPY backend/cli.py ./cli.py

# The sample project (ADR-0040): only what SAMPLE_SOURCES reads.
COPY backend/tests/fixtures/sample_specs/ /app/sample/sample_specs/
COPY backend/tests/fixtures/vault/ /app/sample/vault/
COPY backend/tests/fixtures/azure_devops/ /app/sample/azure_devops/
COPY backend/tests/fixtures/br_requirements.yml \
     backend/tests/fixtures/obsidian_config.yml \
     backend/tests/fixtures/azure_devops_config.yml \
     /app/sample/

COPY --from=frontend /src/frontend/dist/ /app/static/

RUN useradd --system --uid 10001 --home-dir /data knotlore \
    && mkdir -p /data \
    && chown knotlore /data

# KNOTLORE_BIND is where local plugins would bind; inside the container that
# has to be 0.0.0.0. The compose file publishes ports on the host's loopback
# by default (ADR-0032, ADR-0040).
ENV PATH=/opt/venv/bin:$PATH \
    PYTHONPATH=/app \
    PYTHONUNBUFFERED=1 \
    KNOTLORE_BIND=0.0.0.0 \
    KNOTLORE_IN_CONTAINER=1 \
    KNOTLORE_STATIC_DIR=/app/static \
    KNOTLORE_SAMPLE_DIR=/app/sample \
    KNOTLORE_DATA_DIR=/data \
    KNOTLORE_DB_PATH=/data/knotlore.sqlite3 \
    KNOTLORE_CONFIGS_DIR=/data/configs \
    KNOTLORE_FIXTURES_DIR=/app/sample

USER knotlore
EXPOSE 8000
HEALTHCHECK --interval=5s --timeout=3s --start-period=10s --retries=12 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=2)"
CMD ["python", "-m", "uvicorn", "app.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
