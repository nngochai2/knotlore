"""Per-caller Jenkins authentication: forwards each user's own credentials
from the request's Authorization header, so the server stores none."""

from __future__ import annotations

from collections.abc import Mapping

import httpx

from .client import JenkinsClient
from .config import JenkinsConfig

_MISSING_CREDENTIALS_MESSAGE = (
    "Missing or malformed Authorization header; expected 'Basic <base64(user:api_token)>' "
    "or 'Bearer <token>'."
)


class MissingCredentialsError(Exception):
    pass


def authorization_from_headers(headers: Mapping[str, str]) -> str:
    """The caller's Authorization value, normalised; raises if it's absent
    or not Basic/Bearer."""
    auth_header = (headers.get("authorization") or "").strip()
    scheme, _, credentials = auth_header.partition(" ")
    if scheme.lower() not in ("basic", "bearer") or not credentials.strip():
        raise MissingCredentialsError(_MISSING_CREDENTIALS_MESSAGE)
    return f"{scheme.capitalize()} {credentials.strip()}"


def resolve_client_from_headers(
    headers: Mapping[str, str],
    base_config: JenkinsConfig,
    transport: httpx.BaseTransport | None = None,
) -> JenkinsClient:
    return JenkinsClient(
        base_url=base_config.url,
        authorization=authorization_from_headers(headers),
        ssl_verify=base_config.ssl_verify,
        timeout=base_config.timeout,
        transport=transport,
    )
