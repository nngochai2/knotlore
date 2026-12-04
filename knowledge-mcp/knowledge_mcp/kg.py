"""Loads `kg-schema`, the one contract between ingestion and this server
(ADR-0028). It's a directory, not an installed package, so it's loaded by
file location: `KG_SCHEMA_DIR` if set (the Docker image sets it), else the
repo's `kg-schema/` next to `knowledge-mcp/`.
"""

from __future__ import annotations

import importlib.util
import os
from functools import cache
from pathlib import Path
from types import ModuleType

_REPO_KG_SCHEMA = Path(__file__).resolve().parents[2] / "kg-schema"


@cache
def kg_schema() -> ModuleType:
    root = Path(os.environ.get("KG_SCHEMA_DIR") or _REPO_KG_SCHEMA)
    spec = importlib.util.spec_from_file_location("kg_schema", root / "__init__.py")
    if spec is None or spec.loader is None:
        raise ImportError(f"kg-schema not found at {root}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module
