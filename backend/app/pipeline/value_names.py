"""Plain names for the schema constants the Rules page shows (#155): the
config schemas carry them as `x-value-text` (values) and `x-key-text` (keys),
so the page never shows `DEPENDS_ON`. The config keeps the constant."""

from __future__ import annotations

import importlib

_kg_schema = importlib.import_module("kg-schema")

ENTITY_TYPE_NAMES: dict[str, str] = {
    t: t.replace("_", " ").capitalize() for t in _kg_schema.ENTITY_TYPES
}
RELATIONSHIP_TYPE_NAMES: dict[str, str] = {
    t: t.replace("_", " ").lower() for t in _kg_schema.RELATIONSHIP_TYPES
}
FLAG_NAMES: dict[str, str] = {"IGNORECASE": "ignore upper and lower case"}
