"""Default rules for each source type (#152), and how many rules a config has.

The Ingest wizard's "Start from the default rules for this source" saves a
copy of one of these as a new config, named after the Instance, and opens it
in the Rules editor. They are generic starting points, synthetic like the
rest of the repo's samples: the user edits them to fit their own folder.
"""

from __future__ import annotations

import copy
from typing import Any

_DOCX: dict[str, Any] = {
    "name": "Default spec rules",
    "node_label": "REQUIREMENT",
    # One prefix: two prefixes formatted alike would merge BR05 and REQ05.
    "id_pattern": r"^REQ[-\s]*(\d+)$",
    "id_flags": "IGNORECASE",
    "id_format": "REQ{:02d}",
    "title_from": "first_line",
    "category_signals": [
        {"id": "cs-integration", "name": "Integration", "pattern": r"\bapi\b|\binterface\b|\bintegration\b", "flags": "IGNORECASE"},
        {"id": "cs-reporting", "name": "Reporting", "pattern": r"\breport\b|\bdashboard\b", "flags": "IGNORECASE"},
    ],
    "named_extractions": [
        {
            "id": "ne-quoted-terms",
            "name": "terms",
            "pattern": r'"([^"]{3,60})"',
            "group": 1,
            "deduplicate": True,
            "sort": True,
        },
    ],
    "context": {"include_paragraphs": True, "include_non_br_tables": True},
}

_OBSIDIAN: dict[str, Any] = {
    "name": "Default vault rules",
    "include_folders": ["Notes"],
    "tags_folder": "Tags",
    "main_folder": "Notes",
    "subfolder_type_map": {},
    "type_signals": {
        "TASK": ["bug", "fix", "ticket", "todo"],
        "ARCHITECTURE": ["service", "api", "database"],
        "CONVENTION": ["convention", "pattern", "guideline"],
        "BUSINESS_TERM": ["definition", "glossary", "term"],
    },
    "rel_keywords": {
        "depends on": "DEPENDS_ON",
        "uses": "USES",
        "implements": "IMPLEMENTS",
        "see also": "RELATES_TO",
        "related to": "RELATES_TO",
    },
}

_AZURE_DEVOPS: dict[str, Any] = {
    "name": "Default Azure DevOps rules",
    "requirement_id": {"pattern": r"\bREQ[-\s]?(\d+)\b", "flags": "IGNORECASE", "format": "REQ{:02d}"},
    "code_roots": [{"name": "main", "prefixes": ["$/Project/Main/"]}],
}

_GIT: dict[str, Any] = {
    "name": "Default Git rules",
    "code_roots": [{"name": "main", "prefixes": [""]}],
    "issue_keys": [{"pattern": r"\bAB#\d+\b"}, {"pattern": r"\bPROJ-\d+\b"}],
    "requirement_id": {"pattern": r"\bREQ[-\s]?(\d+)\b", "flags": "IGNORECASE", "format": "REQ{:02d}"},
}

CONFIG_TEMPLATES: dict[str, dict[str, Any]] = {
    "docx": _DOCX,
    "obsidian": _OBSIDIAN,
    "azure_devops": _AZURE_DEVOPS,
    "git": _GIT,
}


def config_template(source_type: str) -> dict[str, Any] | None:
    """A copy of the source type's default rules, or None if it has none."""
    template = CONFIG_TEMPLATES.get(source_type)
    return copy.deepcopy(template) if template is not None else None


def _length(value: Any) -> int:
    return len(value) if isinstance(value, (list, dict)) else 0


def rule_count(source_type: str, data: dict[str, Any]) -> int:
    """How many rules a config has, as a config card shows it: a docx rule
    file's layouts, category signals and named extractions; an Obsidian config's
    folder types, type signals, relationship keywords and frontmatter type
    values; an Azure DevOps config's requirement ID pattern and code roots; a Git
    config's issue key patterns too."""
    if source_type == "docx":
        return (
            _length(data.get("layouts"))
            + _length(data.get("category_signals"))
            + _length(data.get("named_extractions"))
        )
    if source_type == "obsidian":
        frontmatter = data.get("frontmatter")
        type_map = frontmatter.get("type_map") if isinstance(frontmatter, dict) else None
        return (
            _length(data.get("subfolder_type_map"))
            + _length(data.get("type_signals"))
            + _length(data.get("rel_keywords"))
            + _length(type_map)
        )
    if source_type == "azure_devops":
        return (1 if data.get("requirement_id") else 0) + _length(data.get("code_roots"))
    if source_type == "git":
        return (
            _length(data.get("issue_keys"))
            + (1 if data.get("requirement_id") else 0)
            + _length(data.get("code_roots"))
        )
    return 0
