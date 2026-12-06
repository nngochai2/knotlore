"""The 422 body for a config that fails validation: `{"errors": [{path,
message}]}`. The Configs API returns it for a bad create or update, and the
preview endpoint for bad unsaved edits (#11), so the Rules page reads one
shape from both.
"""

from __future__ import annotations

from typing import Any

from fastapi import HTTPException

from app.configs.store import ConfigSchemaValidationError


def schema_errors(*errors: tuple[str, str]) -> HTTPException:
    """A 422 listing `(path, message)` pairs; `""` is the whole config."""
    return HTTPException(
        422, {"errors": [{"path": path, "message": message} for path, message in errors]}
    )


def from_validation_error(exc: ConfigSchemaValidationError) -> HTTPException:
    return schema_errors(*((e.path, e.message) for e in exc.errors))
