"""The Plugins API router (spec §8, ADR-0031, ADR-0039).

    GET    /plugins                   -> {plugins[], errors[], bind}
    GET    /plugins/{id}              -> one plugin plus its credential fields
    POST   /plugins                   {id, label, url, description?, health_url?} -> register an external server
    DELETE /plugins/{id}              -> registered external plugins only
    POST   /plugins/{id}/start        -> local, managed plugins only
    POST   /plugins/{id}/stop         -> local, managed plugins only
    PUT    /plugins/{id}/credentials  {fields} -> the plugin's env file

The API never accepts a command to run: local plugins come only from
`plugin.yml` files on disk (ADR-0039), because the API has no
authentication (ADR-0032).
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from typing import Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, Field, field_validator

from app.api._models import ResponseModel
from app.plugins.catalog import NotExternalError, PluginCatalog, PluginEntry
from app.plugins.credentials import CredentialStore, InvalidCredentialsError
from app.plugins.store import DuplicateRegistrationError, Registration
from app.plugins.supervisor import (
    HealthProber,
    LaunchError,
    PluginConflictError,
    State,
    Status,
    Supervisor,
)

TierOut = Literal["core", "maintained", "example"]
KindOut = Literal["local", "unmanaged", "external"]


class PluginOut(ResponseModel):
    id: str
    label: str
    description: str
    tier: TierOut | None = Field(description="null for a third-party (external) server")
    kind: KindOut
    status: State
    enabled: bool | None = Field(description="local plugins only: started on backend boot")
    port: int | None = Field(description="local and unmanaged: the port assistants connect to")
    mcp_path: str | None
    connect_headers: dict[str, str] = Field(
        default_factory=dict,
        description="headers each user adds to their client; values hold <placeholders>",
    )
    url: str | None = Field(description="external: the MCP URL; unmanaged: where the backend reaches it")
    exit_code: int | None = None
    log_tail: list[str] = Field(default_factory=list)
    missing_credentials: list[str] = Field(default_factory=list)


class CredentialOut(ResponseModel):
    key: str
    label: str
    secret: bool
    required: bool
    placeholder: str
    is_set: bool
    value: str | None = Field(description="never returned for a secret")


class PluginDetailOut(PluginOut):
    credentials: list[CredentialOut] = Field(default_factory=list)


class ManifestErrorOut(ResponseModel):
    path: str
    message: str


class PluginListOut(ResponseModel):
    plugins: list[PluginOut]
    errors: list[ManifestErrorOut]
    bind: str = Field(description="the address local plugins bind to (KNOTLORE_BIND)")


def _http_url(value: str) -> str:
    parts = urlsplit(value)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise ValueError("must be an http:// or https:// URL")
    return value


class RegisterPluginRequest(BaseModel):
    id: str = Field(pattern=r"^[a-z][a-z0-9-]*$", max_length=64)
    label: str = Field(min_length=1, max_length=80)
    url: str
    description: str = ""
    health_url: str | None = None

    @field_validator("url")
    @classmethod
    def _check_url(cls, v: str) -> str:
        return _http_url(v)

    @field_validator("health_url")
    @classmethod
    def _check_health_url(cls, v: str | None) -> str | None:
        return _http_url(v) if v else None


class CredentialsRequest(BaseModel):
    fields: dict[str, str]


def create_plugins_router(
    catalog: PluginCatalog,
    supervisor: Supervisor,
    credentials: CredentialStore,
    prober: HealthProber,
) -> APIRouter:
    router = APIRouter(prefix="/plugins", tags=["plugins"])

    def _status(entry: PluginEntry) -> Status:
        if entry.kind == "local":
            assert entry.manifest is not None
            return supervisor.status(entry.manifest)
        if entry.kind == "unmanaged":
            assert entry.manifest is not None and entry.url is not None
            m = entry.manifest
            ok = (
                prober.http_ok(entry.url + m.health_path)
                if m.health_path
                else prober.http_any(entry.url + m.run.mcp_path)
            )
        else:
            assert entry.url is not None
            ok = (
                prober.http_ok(entry.health_url, via_proxy=True)
                if entry.health_url
                else prober.http_any(entry.url, via_proxy=True)
            )
        return Status("reachable" if ok else "unreachable")

    def _out(entry: PluginEntry, status: Status) -> PluginOut:
        m = entry.manifest
        return PluginOut(
            id=entry.id,
            label=entry.label,
            description=entry.description,
            tier=entry.tier,
            kind=entry.kind,
            status=status.state,
            enabled=supervisor.is_enabled(m) if m is not None and entry.kind == "local" else None,
            port=m.run.port if m else None,
            mcp_path=m.run.mcp_path if m else None,
            connect_headers=m.connect_headers if m else {},
            url=entry.url,
            exit_code=status.exit_code,
            log_tail=status.log_tail,
            missing_credentials=credentials.missing_required(m) if m is not None and entry.kind == "local" else [],
        )

    def _detail(entry: PluginEntry) -> PluginDetailOut:
        base = _out(entry, _status(entry))
        creds = (
            [CredentialOut(**asdict(v)) for v in credentials.view(entry.manifest)]
            if entry.manifest is not None and entry.kind == "local"
            else []
        )
        return PluginDetailOut(**base.model_dump(), credentials=creds)

    def _get(plugin_id: str) -> PluginEntry:
        entry = catalog.get(plugin_id)
        if entry is None:
            raise HTTPException(404, f"No plugin {plugin_id!r}")
        return entry

    def _managed(plugin_id: str) -> PluginEntry:
        entry = _get(plugin_id)
        if entry.kind == "external":
            raise HTTPException(409, "External plugins run elsewhere; Knotlore only checks that they answer")
        if entry.kind == "unmanaged":
            raise HTTPException(409, "This plugin is run outside Knotlore (a KNOTLORE_PLUGIN_<ID>_URL override is set)")
        return entry

    @router.get("", response_model=PluginListOut)
    def list_plugins() -> PluginListOut:
        entries = catalog.entries()
        with ThreadPoolExecutor(max_workers=8) as pool:
            statuses = list(pool.map(_status, entries))
        return PluginListOut(
            plugins=[_out(e, s) for e, s in zip(entries, statuses)],
            errors=[ManifestErrorOut(path=str(e.path), message=e.message) for e in catalog.errors],
            bind=supervisor.bind,
        )

    @router.get("/{plugin_id}", response_model=PluginDetailOut)
    def get_plugin(plugin_id: str) -> PluginDetailOut:
        return _detail(_get(plugin_id))

    @router.post("", response_model=PluginDetailOut, status_code=201)
    def register_plugin(body: RegisterPluginRequest) -> PluginDetailOut:
        try:
            entry = catalog.register(
                Registration(
                    id=body.id,
                    label=body.label,
                    url=body.url,
                    description=body.description,
                    health_url=body.health_url,
                )
            )
        except DuplicateRegistrationError:
            raise HTTPException(409, f"A plugin with id {body.id!r} already exists") from None
        return _detail(entry)

    @router.delete("/{plugin_id}", status_code=204)
    def unregister_plugin(plugin_id: str) -> Response:
        try:
            removed = catalog.unregister(plugin_id)
        except NotExternalError:
            raise HTTPException(409, "Only registered external plugins can be removed") from None
        if not removed:
            raise HTTPException(404, f"No plugin {plugin_id!r}")
        return Response(status_code=204)

    @router.post("/{plugin_id}/start", response_model=PluginDetailOut)
    def start_plugin(plugin_id: str) -> PluginDetailOut:
        entry = _managed(plugin_id)
        assert entry.manifest is not None
        try:
            supervisor.start(entry.manifest)
        except PluginConflictError as exc:
            raise HTTPException(409, str(exc)) from None
        except LaunchError as exc:
            raise HTTPException(500, str(exc)) from None
        return _detail(entry)

    @router.post("/{plugin_id}/stop", response_model=PluginDetailOut)
    def stop_plugin(plugin_id: str) -> PluginDetailOut:
        entry = _managed(plugin_id)
        assert entry.manifest is not None
        supervisor.stop(entry.manifest)
        return _detail(entry)

    @router.put("/{plugin_id}/credentials", response_model=PluginDetailOut)
    def put_credentials(plugin_id: str, body: CredentialsRequest) -> PluginDetailOut:
        entry = _managed(plugin_id)
        assert entry.manifest is not None
        try:
            credentials.write(entry.manifest, body.fields)
        except InvalidCredentialsError as exc:
            raise HTTPException(422, str(exc)) from None
        return _detail(entry)

    return router
