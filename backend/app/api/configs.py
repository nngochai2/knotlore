"""The Configs API router (spec §7, §8): CRUD over parsing-rule config YAML
on disk, validated against the docx rule-file JSON Schema
(`pipeline/rules/schema.py`) or the Obsidian source-config JSON Schema
(`pipeline/sources/obsidian.py`, ADR-0004) depending on a config's detected
source type.

    GET    /configs            -> list rule sets (id, source_type, title)
    GET    /configs/{id}       -> full config as parsed YAML + its JSON Schema
    POST   /configs            {id, source_type, data} -> validated create
    PUT    /configs/{id}       {data} -> validated update
    GET    /config-templates/{source_type} -> that source type's default rules (#152)

YAML on disk stays the source of truth (spec §7) -- this router only
translates HTTP in and out of `ConfigsStore`, which is the one thing that
actually touches the filesystem.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.api._models import ResponseModel
from app.api._schema_errors import from_validation_error
from app.configs.store import (
    ConfigAlreadyExistsError,
    ConfigDetail,
    ConfigNotFoundError,
    ConfigSchemaValidationError,
    ConfigSummary,
    ConfigsStore,
    InvalidConfigIdError,
)
from app.configs.templates import config_template
from app.pipeline.sources.azure_devops.client import env_is_set
from app.pipeline.sources.azure_devops.config import credential_variables


class ConfigSummaryOut(ResponseModel):
    id: str
    source_type: str
    title: str
    # Its rules, counted as `configs/templates.py:rule_count` says (#152).
    rule_count: int


class ConfigDetailOut(ResponseModel):
    id: str
    source_type: str
    title: str
    data: dict[str, Any]
    json_schema: dict[str, Any]


class CredentialVariableOut(ResponseModel):
    """A variable a config names, and whether it is set: never its value."""

    field: str
    name: str
    is_set: bool


class CredentialsOut(ResponseModel):
    variables: list[CredentialVariableOut]


class ConfigListResponse(ResponseModel):
    configs: list[ConfigSummaryOut]


class ConfigTemplateOut(ResponseModel):
    source_type: str
    # A valid config of that source type, to save as a new config.
    data: dict[str, Any]


class CreateConfigRequest(BaseModel):
    id: str
    source_type: str
    data: dict[str, Any]


class UpdateConfigRequest(BaseModel):
    data: dict[str, Any]


def _to_summary_out(summary: ConfigSummary) -> ConfigSummaryOut:
    return ConfigSummaryOut(
        id=summary.id, source_type=summary.source_type, title=summary.title, rule_count=summary.rule_count
    )


def _to_detail_out(detail: ConfigDetail) -> ConfigDetailOut:
    return ConfigDetailOut(
        id=detail.id,
        source_type=detail.source_type,
        title=detail.title,
        data=detail.data,
        json_schema=detail.json_schema,
    )


def create_configs_router(store: ConfigsStore) -> APIRouter:
    router = APIRouter(prefix="/configs", tags=["configs"])

    @router.get("", response_model=ConfigListResponse)
    async def list_configs() -> ConfigListResponse:
        return ConfigListResponse(configs=[_to_summary_out(s) for s in store.list_configs()])

    @router.get("/{config_id}", response_model=ConfigDetailOut)
    async def get_config(config_id: str) -> ConfigDetailOut:
        try:
            detail = store.get_config(config_id)
        except ConfigNotFoundError as exc:
            raise HTTPException(404, "Config not found") from exc
        return _to_detail_out(detail)

    @router.get("/{config_id}/credentials", response_model=CredentialsOut)
    async def get_credentials(config_id: str) -> CredentialsOut:
        """Whether each environment variable the saved config names is set
        in the backend's environment (#144, ADR-0037). The value is never
        read into the response, and the names come only from the config."""
        try:
            detail = store.get_config(config_id)
        except ConfigNotFoundError as exc:
            raise HTTPException(404, "Config not found") from exc
        if detail.source_type != "azure_devops":
            return CredentialsOut(variables=[])
        return CredentialsOut(
            variables=[
                CredentialVariableOut(field=field, name=name, is_set=env_is_set(name))
                for field, name in credential_variables(detail.data)
            ]
        )

    @router.post("", response_model=ConfigDetailOut, status_code=201)
    async def create_config(payload: CreateConfigRequest) -> ConfigDetailOut:
        try:
            detail = store.create_config(payload.id, payload.source_type, payload.data)
        except InvalidConfigIdError as exc:
            raise HTTPException(422, str(exc)) from exc
        except ConfigAlreadyExistsError as exc:
            raise HTTPException(409, f"Config {payload.id!r} already exists") from exc
        except ConfigSchemaValidationError as exc:
            raise from_validation_error(exc) from exc
        return _to_detail_out(detail)

    @router.put("/{config_id}", response_model=ConfigDetailOut)
    async def update_config(config_id: str, payload: UpdateConfigRequest) -> ConfigDetailOut:
        try:
            detail = store.update_config(config_id, payload.data)
        except ConfigNotFoundError as exc:
            raise HTTPException(404, "Config not found") from exc
        except ConfigSchemaValidationError as exc:
            raise from_validation_error(exc) from exc
        return _to_detail_out(detail)

    return router


def create_config_templates_router() -> APIRouter:
    router = APIRouter(prefix="/config-templates", tags=["configs"])

    @router.get("/{source_type}", response_model=ConfigTemplateOut)
    async def get_config_template(source_type: str) -> ConfigTemplateOut:
        """The source type's default rules, which the Ingest wizard saves as
        a new config with `POST /configs` (#152). Nothing is written here."""
        data = config_template(source_type)
        if data is None:
            raise HTTPException(404, f"No template for source_type {source_type!r}")
        return ConfigTemplateOut(source_type=source_type, data=data)

    return router
