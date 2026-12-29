"""Git history source config: JSON Schema + typed config (spec §7, ADR-0048)."""

from __future__ import annotations

import datetime
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from jsonschema import Draft202012Validator, ValidationError
from jsonschema.exceptions import best_match

from app.pipeline.rules.engine import parse_flags
from app.pipeline.sources.code_files import CodeRoot
from app.pipeline.value_names import FLAG_NAMES

DEFAULT_REF = "HEAD"
DEFAULT_MAX_COMMITS = 10_000
DEFAULT_MAX_FILES_PER_COMMIT = 200


def _flags() -> dict[str, Any]:
    return {
        "title": "Upper and lower case",
        "description": "Ignoring case matches abc-1 as well as ABC-1.",
        "type": "string",
        "x-suggestions": list(FLAG_NAMES),
        "x-value-text": FLAG_NAMES,
        "x-essential": False,
        "x-default-text": "Case matters",
    }


GIT_CONFIG_SCHEMA: dict[str, Any] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "title": "Git history source config",
    "type": "object",
    "required": ["name", "code_roots"],
    "additionalProperties": False,
    "x-order": [
        "name",
        "code_roots",
        "issue_keys",
        "requirement_id.pattern",
        "branch_names",
        "since",
        "ref",
        "max_commits",
        "max_files_per_commit",
        "requirement_id.format",
        "requirement_id.flags",
    ],
    "x-summary": [
        "These rules are called {name}.",
        "Knotlore will link commits to code under {code_roots}.",
        "It will read issue keys that look like {issue_keys}.",
        "It will find requirement IDs that look like {requirement_id.pattern}, and write them as {requirement_id.format}.",
        "It will read commits since {since}.",
    ],
    "properties": {
        "name": {
            "title": "Config name",
            "description": "What this set of rules is called in Knotlore.",
            "type": "string",
            "minLength": 1,
            "x-essential": True,
            "x-question": "What should this config be called?",
            "x-example": "Billing repository rules",
        },
        "code_roots": {
            "title": "Your code folders",
            "description": "Folders in the repository that hold your code, so commits link to the files they changed.",
            "type": "array",
            "minItems": 1,
            "x-essential": True,
            "x-question": "Where does your code live in the repository?",
            "x-example": "src",
            "x-line": "{name}: {prefixes}",
            "x-default-text": "no code folders yet",
            "items": {
                "type": "object",
                "required": ["name"],
                "additionalProperties": False,
                "properties": {
                    "name": {
                        "title": "Short name",
                        "description": (
                            "What this code folder is called in the graph. Use the same name as your "
                            "Azure DevOps source to share its files."
                        ),
                        "type": "string",
                        "minLength": 1,
                    },
                    "prefixes": {
                        "title": "Folders",
                        "description": "Folders in the repository that hold this code. Empty is all of it.",
                        "type": "array",
                        "minItems": 1,
                        "items": {"type": "string"},
                        "default": [""],
                    },
                },
            },
        },
        "issue_keys": {
            "title": "Issue keys",
            "description": "How issue keys look in commit messages and branch names.",
            "type": "array",
            "x-essential": True,
            "x-question": "How do issue keys look in your commit messages?",
            "x-example": "ABC-123, AB#456",
            "x-line": "{pattern}",
            "x-default-text": "nothing, so no issue keys are read",
            "items": {
                "type": "object",
                "required": ["pattern"],
                "additionalProperties": False,
                "properties": {
                    "pattern": {
                        "title": "Pattern",
                        "description": "A regular expression that matches one issue key.",
                        "type": "string",
                        "minLength": 1,
                        "x-kind": "pattern",
                    },
                    "flags": _flags(),
                    "format": {
                        "title": "How the key is written in the graph",
                        "description": (
                            "Such as AB#{}. It fills in the pattern's first group, so the pattern #(\\d+) writes "
                            "#123 as AB#123, while #\\d+ with no group writes AB##123."
                        ),
                        "type": "string",
                        "x-essential": False,
                        "x-default-text": "as found",
                    },
                },
            },
        },
        "requirement_id": {
            "title": "Requirement IDs",
            "description": "How requirement IDs are found in commit messages and branch names.",
            "type": "object",
            "required": ["pattern"],
            "additionalProperties": False,
            "x-group": True,
            "properties": {
                "pattern": {
                    "title": "How requirement IDs look",
                    "description": "Knotlore finds these IDs and records them on the commit.",
                    "type": "string",
                    "minLength": 1,
                    "x-kind": "pattern",
                    "x-essential": True,
                    "x-question": "How do requirement IDs look in your commit messages?",
                    "x-example": "BR01, BR-12, br 7",
                },
                "format": {
                    "title": "How IDs are written in the graph",
                    "description": "Turns every match into one spelling, so br 1 and BR-01 become one requirement.",
                    "type": "string",
                    "x-essential": False,
                    "x-example": "BR{:02d} writes 1 as BR01",
                    "x-default-text": "found",
                },
                "flags": _flags(),
            },
        },
        "branch_names": {
            "title": "Read branch names",
            "description": "Keys in the branch name of a merge commit count for the commits it brought in.",
            "type": "boolean",
            "default": True,
            "x-essential": False,
            "x-default-text": "On",
        },
        "since": {
            "title": "Read commits since",
            "description": "A date as 2025-01-31. Commits made before it are left out.",
            "type": "string",
            "pattern": r"^\d{4}-\d{2}-\d{2}$",
            "x-essential": False,
            "x-example": "2025-01-01",
            "x-default-text": "the first commit",
        },
        "ref": {
            "title": "Branch or tag to read",
            "description": "Such as origin/main, to keep it while you work on another branch.",
            "type": "string",
            "minLength": 1,
            "default": DEFAULT_REF,
            "x-essential": False,
            "x-default-text": "the checked-out branch",
        },
        "max_commits": {
            "title": "Most commits to read",
            "description": "The newest ones are kept.",
            "type": "integer",
            "minimum": 1,
            "default": DEFAULT_MAX_COMMITS,
            "x-essential": False,
            "x-default-text": "10000",
        },
        "max_files_per_commit": {
            "title": "Most files one commit links",
            "description": "A commit that changes more, such as a reformat, links no files.",
            "type": "integer",
            "minimum": 1,
            "default": DEFAULT_MAX_FILES_PER_COMMIT,
            "x-essential": False,
            "x-default-text": "200",
        },
    },
}


@dataclass(frozen=True)
class PatternRule:
    pattern: str
    flags: str = ""
    # "" writes an issue key as found; a requirement ID's default is "{}".
    format: str = ""

    def compile(self) -> re.Pattern[str]:
        return re.compile(self.pattern, parse_flags(self.flags))


@dataclass(frozen=True)
class GitConfig:
    name: str
    # Prefixes are '' or folders ending in '/'.
    code_roots: tuple[CodeRoot, ...]
    ref: str = DEFAULT_REF
    since: datetime.date | None = None
    max_commits: int = DEFAULT_MAX_COMMITS
    max_files_per_commit: int = DEFAULT_MAX_FILES_PER_COMMIT
    issue_keys: tuple[PatternRule, ...] = ()
    requirement_id: PatternRule | None = None
    branch_names: bool = True


def with_text_dates(raw: dict[str, Any]) -> dict[str, Any]:
    """YAML reads an unquoted `since: 2025-01-01` as a date."""
    since = raw.get("since")
    if type(since) is datetime.date:
        return {**raw, "since": since.isoformat()}
    return raw


def validate_git_config(raw: dict[str, Any]) -> None:
    error = best_match(Draft202012Validator(GIT_CONFIG_SCHEMA).iter_errors(raw))
    if error is not None:
        raise error
    if "since" in raw:
        try:
            datetime.date.fromisoformat(raw["since"])
        except ValueError as exc:
            raise ValidationError(f"{raw['since']!r} is not a date", path=["since"]) from exc
    patterns: list[tuple[list[str | int], dict[str, Any]]] = [
        (["issue_keys", i, "pattern"], rule) for i, rule in enumerate(raw.get("issue_keys", []))
    ]
    if "requirement_id" in raw:
        patterns.append((["requirement_id", "pattern"], raw["requirement_id"]))
    for path, rule in patterns:
        try:
            re.compile(rule["pattern"])
        except re.error as exc:
            raise ValidationError(f"{rule['pattern']!r} is not a regular expression: {exc}", path=path) from exc


def _folder_prefix(prefix: str) -> str:
    folder = prefix.strip("/")
    return f"{folder}/" if folder else ""


def git_config_from_dict(raw: dict[str, Any]) -> GitConfig:
    raw = with_text_dates(raw)
    validate_git_config(raw)
    requirement = raw.get("requirement_id")
    return GitConfig(
        name=raw["name"],
        code_roots=tuple(
            CodeRoot(name=r["name"], prefixes=tuple(_folder_prefix(p) for p in r.get("prefixes", [""])))
            for r in raw["code_roots"]
        ),
        ref=raw.get("ref", DEFAULT_REF),
        since=datetime.date.fromisoformat(raw["since"]) if "since" in raw else None,
        max_commits=raw.get("max_commits", DEFAULT_MAX_COMMITS),
        max_files_per_commit=raw.get("max_files_per_commit", DEFAULT_MAX_FILES_PER_COMMIT),
        issue_keys=tuple(
            PatternRule(r["pattern"], r.get("flags", ""), r.get("format", "")) for r in raw.get("issue_keys", [])
        ),
        requirement_id=PatternRule(
            requirement["pattern"], requirement.get("flags", ""), requirement.get("format", "{}")
        )
        if requirement
        else None,
        branch_names=raw.get("branch_names", True),
    )


def load_git_config(path: str) -> GitConfig:
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    return git_config_from_dict(raw)
