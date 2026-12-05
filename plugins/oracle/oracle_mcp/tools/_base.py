"""Helpers shared by the tool modules."""

from __future__ import annotations

import json
from typing import Any

from ..errors import ToolFailure

__all__ = ["ToolFailure", "to_json"]


def to_json(data: Any) -> str:
    return json.dumps(data, indent=2, default=str)
