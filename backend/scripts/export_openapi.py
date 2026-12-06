"""Write the backend's OpenAPI schema to a file, for the frontend's generated
API client (ADR-0033, #34).

Usage, from `backend/`, with the dependencies installed from `uv.lock` (#56):

    uv run --locked python scripts/export_openapi.py ../frontend/openapi.json

It builds the app with `create_app()` and reads `app.openapi()`. Nothing
is served, the lifespan never runs (no plugins start, no seed), and no
Neo4j is needed. The app's stores (database, data dir, configs) are pointed
at a throwaway directory, so the export writes nothing into the repo; on
Windows that scratch directory may outlive the run, because the app keeps
its SQLite file open. CI runs this and fails if the committed
schema or the generated client differs (`.github/workflows/ci.yml`,
`frontend` job).
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
REPO = BACKEND.parent  # holds kg-schema/, which the backend imports


def main(argv: list[str]) -> None:
    if len(argv) != 2:
        sys.exit("usage: python scripts/export_openapi.py <output.json>")
    out = Path(argv[1])
    # The app keeps its SQLite file open; on Windows the scratch dir then
    # cannot be removed, which is harmless.
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as scratch:
        os.environ["KNOTLORE_DB_PATH"] = str(Path(scratch) / "knotlore.sqlite3")
        os.environ["KNOTLORE_DATA_DIR"] = scratch
        os.environ["KNOTLORE_CONFIGS_DIR"] = str(Path(scratch) / "configs")
        sys.path[:0] = [str(BACKEND), str(REPO)]
        from app.main import create_app

        schema = create_app().openapi()
    # LF on every OS, so the CI diff check matches a Windows export.
    out.write_text(json.dumps(schema, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    print(f"wrote {out} ({len(schema['paths'])} paths)")


if __name__ == "__main__":
    main(sys.argv)
