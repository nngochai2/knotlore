"""Suggest rules from the user's folder (#153, ADR-0046):

    POST /configs/suggest   {source_type, source_path} -> {draft, suggestions, unmapped, sampled, ...}

Reads a sample of the folder, within the server's limits, and proposes a
draft config with the evidence for each guess (`pipeline/suggest/`). It
writes nothing: the draft is reviewed in the Rules editor and saved, if at
all, with `POST /configs`; `POST /configs/preview` previews it meanwhile.

A folder that is missing, unreadable or holds no documents gets the
messages a run gives, with the same Docker hints (#122, #139), as a 422
whose detail is `{error_code, message}`.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.api._models import ResponseModel
from app.configs.store import schema_for
from app.pipeline.sources.base import SourceNotFoundError, SourceUnavailableError
from app.pipeline.sources.files import NOTHING_REMOVED
from app.pipeline.suggest import SUGGEST_SOURCES, EmptyFolderError, as_dict, suggest_config
from app.pipeline.suggest.types import Limits
from app.runtime import DockerRuntime

_DOCUMENTS = {"obsidian": "notes", "docx": "Word documents"}


class SuggestRequest(BaseModel):
    source_type: str
    source_path: str


class SampleOut(ResponseModel):
    """A requirement a layout reads in the sample."""

    id: str
    # Its start, if it is long.
    text: str
    words: int
    document: str


class SuggestionOut(ResponseModel):
    id: str
    label: str
    # What the guess is based on, e.g. "folder `Architecture/`: 23 notes → ARCHITECTURE".
    evidence: str
    # Already in the draft. Otherwise uncertain: only a tick adds it.
    applied: bool
    # Where `value` goes in the config: a list there gains it, anything else is replaced.
    path: list[str]
    value: Any
    # A layout's only: how many requirements it reads in the sample, a few of
    # them (one of each prefix first) and the prefixes, the most frequent first.
    sample_count: int = 0
    samples: list[SampleOut] = []
    prefixes: list[str] = []
    # Why it is offered unticked.
    doubt: str = ""
    # False when most of what it reads is more likely something else: listed last.
    likely: bool = True


class FindingOut(ResponseModel):
    subject: str
    # no_matching_type | not_included | not_found | unsupported | kept_as_written | left_as_status
    reason: str
    evidence: str


class SuggestOut(ResponseModel):
    source_type: str
    # A valid config of that source type, not saved.
    draft: dict[str, Any]
    # The schema the draft is edited with, as `GET /configs/{id}` gives it.
    json_schema: dict[str, Any]
    suggestions: list[SuggestionOut]
    unmapped: list[FindingOut]
    # Only part of the folder was read: a cap or the time limit was reached.
    sampled: bool
    # Documents read, and documents found.
    scanned: int
    found: int


def create_suggest_router(
    limits: Limits = Limits(),
    docker: DockerRuntime | None = None,
    hide: Callable[[str], str] = str,
    used: Callable[[str], None] = lambda path: None,
) -> APIRouter:
    """`used` hears of each folder asked about (#213)."""
    router = APIRouter(prefix="/configs", tags=["configs"])

    def folder_error(code: str, message: str) -> HTTPException:
        return HTTPException(422, {"error_code": code, "message": message})

    def suggest(payload: SuggestRequest) -> SuggestOut:
        try:
            result = suggest_config(payload.source_type, payload.source_path, limits)
        except SourceNotFoundError as exc:
            hint = f" {docker.missing_folder_hint()}" if docker is not None else ""
            raise folder_error("source_not_found", hide(str(exc).removesuffix(NOTHING_REMOVED)) + hint) from exc
        except SourceUnavailableError as exc:
            raise folder_error("source_unavailable", hide(str(exc).removesuffix(NOTHING_REMOVED))) from exc
        except EmptyFolderError as exc:
            hint = f" {docker.empty_folder_hint()}" if docker is not None else ""
            kind = _DOCUMENTS[payload.source_type]
            message = f"Found no {kind} in '{payload.source_path}' to suggest rules from."
            shown = hide(message) if hide(message) != message else message + hint
            raise folder_error("empty_source", shown) from exc
        schema = schema_for(payload.source_type)
        assert schema is not None
        return SuggestOut(**as_dict(result), json_schema=schema)

    @router.post("/suggest", response_model=SuggestOut)
    async def suggest_rules(payload: SuggestRequest) -> SuggestOut:
        """A draft config for the folder, with the evidence for each guess.
        Read-only: nothing is written anywhere."""
        if payload.source_type not in SUGGEST_SOURCES:
            raise HTTPException(
                422,
                f"No suggestions for source_type {payload.source_type!r}; expected one of {list(SUGGEST_SOURCES)}",
            )
        if not payload.source_path.strip():
            raise HTTPException(422, "source_path can't be blank")
        used(payload.source_path)
        # In a worker thread: reading a large folder takes a while.
        return await asyncio.to_thread(suggest, payload)

    return router
