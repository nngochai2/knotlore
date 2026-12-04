"""Per-plugin credential files (ADR-0039): `<data dir>/plugins/<id>.env`.

Outside the source tree, so a plugin folder can never be committed with its
secrets in it. The backend reads the file and passes the values to the
plugin's process as environment variables; plugins never parse it. The
format is `KEY=value` per line, split at the first `=`, with no quoting, so
values can't contain line breaks.
"""

from __future__ import annotations

import os
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from app.plugins.manifest import Manifest


class InvalidCredentialsError(ValueError):
    pass


@dataclass(frozen=True)
class CredentialView:
    """One credential field as the API shows it: secrets only as `is_set`."""

    key: str
    label: str
    secret: bool
    required: bool
    placeholder: str
    is_set: bool
    value: str | None = field(default=None)


class CredentialStore:
    def __init__(self, directory: Path) -> None:
        self._dir = directory

    def path(self, plugin_id: str) -> Path:
        return self._dir / f"{plugin_id}.env"

    def read(self, plugin_id: str) -> dict[str, str]:
        try:
            text = self.path(plugin_id).read_text(encoding="utf-8")
        except FileNotFoundError:
            return {}
        values: dict[str, str] = {}
        for line in text.splitlines():
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            values[key] = value
        return values

    def env_for(self, manifest: Manifest) -> dict[str, str]:
        """The stored values of the keys the manifest declares, and nothing else."""
        declared = {c.key for c in manifest.credentials}
        return {k: v for k, v in self.read(manifest.id).items() if k in declared}

    def missing_required(self, manifest: Manifest) -> list[str]:
        values = self.env_for(manifest)
        return [c.key for c in manifest.credentials if c.required and not values.get(c.key)]

    def view(self, manifest: Manifest) -> list[CredentialView]:
        values = self.env_for(manifest)
        return [
            CredentialView(
                key=c.key,
                label=c.label,
                secret=c.secret,
                required=c.required,
                placeholder=c.placeholder,
                is_set=bool(values.get(c.key)),
                value=None if c.secret else values.get(c.key),
            )
            for c in manifest.credentials
        ]

    def write(self, manifest: Manifest, fields: Mapping[str, str]) -> None:
        """Merge `fields` into the plugin's file. A secret sent empty keeps
        its value; an empty non-secret is cleared; a key left out is kept."""
        declared = {c.key: c for c in manifest.credentials}
        unknown = sorted(set(fields) - set(declared))
        if unknown:
            raise InvalidCredentialsError(f"not declared by plugin {manifest.id!r}: {', '.join(unknown)}")
        for key, value in fields.items():
            if any(ch in value for ch in "\r\n\x00"):
                raise InvalidCredentialsError(f"{key}: values can't contain line breaks")

        values = self.env_for(manifest)
        for key, value in fields.items():
            if value:
                values[key] = value
            elif not declared[key].secret:
                values.pop(key, None)

        ordered = [c.key for c in manifest.credentials if c.key in values]
        text = "".join(f"{key}={values[key]}\n" for key in ordered)
        self._atomic_write(self.path(manifest.id), text)

    @staticmethod
    def _atomic_write(path: Path, text: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
        try:
            if os.name != "nt":
                os.chmod(tmp, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(text)
            os.replace(tmp, path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise
