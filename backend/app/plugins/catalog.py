"""The plugin catalog (ADR-0039): one list of everything on the MCP/Plugins
page, merged from three places:

- manifests on disk: **local** plugins the backend runs;
- `KNOTLORE_PLUGIN_<ID>_URL` overrides, which make a local plugin
  **unmanaged** (run elsewhere, e.g. its own compose service; health-checked
  only);
- registrations in SQLite: **external** third-party servers, URL only.

Manifests are read once, when the backend starts; registrations are read
live.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

from app.plugins.manifest import Manifest, ManifestError, Tier
from app.plugins.store import DuplicateRegistrationError, PluginStore, Registration

logger = logging.getLogger(__name__)

Kind = Literal["local", "unmanaged", "external"]

_TIER_ORDER = {"core": 0, "maintained": 1, "example": 2, None: 3}


def override_env_name(plugin_id: str) -> str:
    return f"KNOTLORE_PLUGIN_{plugin_id.upper().replace('-', '_')}_URL"


@dataclass(frozen=True)
class PluginEntry:
    id: str
    label: str
    description: str
    tier: Tier | None  # None: a third-party (external) server
    kind: Kind
    manifest: Manifest | None = None  # local and unmanaged
    url: str | None = None  # unmanaged: the base URL to probe; external: the MCP URL
    health_url: str | None = None  # external only


class NotExternalError(Exception):
    """Only registered external plugins can be removed through the API."""


class PluginCatalog:
    def __init__(
        self,
        manifests: list[Manifest],
        errors: list[ManifestError],
        store: PluginStore,
        env: Mapping[str, str],
    ) -> None:
        self._manifests = {m.id: m for m in manifests}
        self.errors = errors
        self._store = store
        self._overrides: dict[str, str] = {}
        for m in manifests:
            url = env.get(override_env_name(m.id), "").strip()
            if url:
                self._overrides[m.id] = url.rstrip("/")

    @property
    def manifests(self) -> list[Manifest]:
        return list(self._manifests.values())

    def managed_manifests(self) -> list[Manifest]:
        """The local plugins the backend itself runs."""
        return [m for m in self._manifests.values() if m.id not in self._overrides]

    def _local_entry(self, m: Manifest) -> PluginEntry:
        override = self._overrides.get(m.id)
        return PluginEntry(
            id=m.id,
            label=m.label,
            description=m.description,
            tier=m.tier,
            kind="unmanaged" if override else "local",
            manifest=m,
            url=override,
        )

    @staticmethod
    def _external_entry(r: Registration) -> PluginEntry:
        return PluginEntry(
            id=r.id,
            label=r.label,
            description=r.description,
            tier=None,
            kind="external",
            url=r.url,
            health_url=r.health_url,
        )

    def entries(self) -> list[PluginEntry]:
        entries = [self._local_entry(m) for m in self._manifests.values()]
        entries += [self._external_entry(r) for r in self._store.registrations() if r.id not in self._manifests]
        return sorted(entries, key=lambda e: (_TIER_ORDER[e.tier], e.label.lower(), e.id))

    def get(self, plugin_id: str) -> PluginEntry | None:
        if plugin_id in self._manifests:
            return self._local_entry(self._manifests[plugin_id])
        for r in self._store.registrations():
            if r.id == plugin_id:
                return self._external_entry(r)
        return None

    def register(self, registration: Registration) -> PluginEntry:
        if registration.id in self._manifests:
            raise DuplicateRegistrationError(registration.id)
        self._store.register(registration)
        return self._external_entry(registration)

    def unregister(self, plugin_id: str) -> bool:
        if plugin_id in self._manifests:
            raise NotExternalError(plugin_id)
        return self._store.unregister(plugin_id)
