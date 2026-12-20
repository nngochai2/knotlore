"""Plugin manifest v1 (ADR-0031, ADR-0039): load and validate `plugin.yml`.

A manifest describes a *local* plugin: one the backend runs from disk.
External servers are registered through the API and never have one. The
JSON Schema lives at the repo root (`plugins/manifest.schema.v1.json`) so
plugin authors can validate against it without the backend.
"""

from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

import yaml
from jsonschema import Draft202012Validator

REPO_ROOT = Path(__file__).resolve().parents[3]
SCHEMA_PATH = REPO_ROOT / "plugins" / "manifest.schema.v1.json"
MANIFEST_FILENAME = "plugin.yml"
SUPPORTED_VERSION = 1

# The backend sets these for every local plugin; a manifest can't claim them.
RESERVED_ENV_KEYS = frozenset({"KNOTLORE_BIND", "KNOTLORE_MCP_PORT"})

Tier = Literal["core", "maintained", "example"]

_validator = Draft202012Validator(json.loads(SCHEMA_PATH.read_text(encoding="utf-8")))


class ManifestError(Exception):
    """A manifest that can't be used, with the file it came from."""

    def __init__(self, path: Path, message: str) -> None:
        super().__init__(f"{path}: {message}")
        self.path = path
        self.message = message


@dataclass(frozen=True)
class CredentialField:
    key: str
    label: str
    secret: bool
    required: bool = False
    placeholder: str = ""


@dataclass(frozen=True)
class RunSpec:
    command: tuple[str, ...]
    port: int
    mcp_path: str


@dataclass(frozen=True)
class Manifest:
    id: str
    label: str
    description: str
    tier: Tier
    run: RunSpec
    health_path: str | None
    credentials: tuple[CredentialField, ...]
    path: Path
    # Header name -> a value with a <placeholder>, for the Connect snippets.
    connect_headers: dict[str, str] = field(default_factory=dict)

    @property
    def folder(self) -> Path:
        return self.path.parent


def _location(error_path: Any) -> str:
    return ".".join(str(p) for p in error_path) or "(top level)"


def load_manifest(path: Path) -> Manifest:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ManifestError(path, f"not valid YAML: {exc}") from None
    except OSError as exc:
        raise ManifestError(path, f"can't be read: {exc}") from None

    if not isinstance(data, dict):
        raise ManifestError(path, "must be a YAML mapping")
    if "manifest_version" not in data:
        raise ManifestError(path, f"manifest_version: missing (this Knotlore reads version {SUPPORTED_VERSION})")
    version = data["manifest_version"]
    if version != SUPPORTED_VERSION or isinstance(version, bool):
        raise ManifestError(
            path, f"unsupported manifest_version {version!r} (this Knotlore reads version {SUPPORTED_VERSION})"
        )

    errors = sorted(_validator.iter_errors(data), key=lambda e: list(e.absolute_path))
    if errors:
        raise ManifestError(
            path, "; ".join(f"{_location(e.absolute_path)}: {e.message}" for e in errors)
        )

    credentials = tuple(
        CredentialField(
            key=c["key"],
            label=c["label"],
            secret=c["secret"],
            required=c.get("required", False),
            placeholder=c.get("placeholder", ""),
        )
        for c in data.get("credentials", [])
    )
    seen: set[str] = set()
    for c in credentials:
        if c.key in RESERVED_ENV_KEYS:
            raise ManifestError(path, f"credentials: {c.key} is reserved; the backend sets it")
        if c.key in seen:
            raise ManifestError(path, f"credentials: {c.key} is declared twice")
        seen.add(c.key)

    run = data["run"]
    return Manifest(
        id=data["id"],
        label=data["label"],
        description=data.get("description", ""),
        tier=data["tier"],
        run=RunSpec(command=tuple(run["command"]), port=run["port"], mcp_path=run["mcp_path"]),
        health_path=data.get("health_path"),
        credentials=credentials,
        path=path,
        connect_headers=dict(data.get("connect", {}).get("headers", {})),
    )


def _candidate_paths(roots: list[Path]) -> list[Path]:
    """A root that holds a plugin.yml is a plugin; otherwise each of its
    immediate subfolders that holds one is."""
    paths: list[Path] = []
    for root in roots:
        if (root / MANIFEST_FILENAME).is_file():
            paths.append(root / MANIFEST_FILENAME)
        elif root.is_dir():
            paths.extend(sorted(root.glob(f"*/{MANIFEST_FILENAME}")))
    return paths


def discover_manifests(roots: list[Path]) -> tuple[list[Manifest], list[ManifestError]]:
    """Every valid manifest under `roots`, and an error for each one that
    isn't. A broken manifest never stops the others loading; manifests that
    share an id or a port are all rejected, naming each other."""
    loaded: list[Manifest] = []
    errors: list[ManifestError] = []
    for path in _candidate_paths(roots):
        try:
            loaded.append(load_manifest(path))
        except ManifestError as exc:
            errors.append(exc)

    rejected: set[Path] = set()
    for what, key in (("id", lambda m: m.id), ("port", lambda m: str(m.run.port))):
        groups: dict[str, list[Manifest]] = defaultdict(list)
        for m in loaded:
            groups[key(m)].append(m)
        for value, group in groups.items():
            if len(group) < 2:
                continue
            files = ", ".join(str(m.path) for m in group)
            for m in group:
                if m.path not in rejected:
                    rejected.add(m.path)
                    errors.append(ManifestError(m.path, f"{what} {value!r} is also used by: {files}"))

    return [m for m in loaded if m.path not in rejected], errors
