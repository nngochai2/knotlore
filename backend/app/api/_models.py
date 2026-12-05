"""The base for every API response model.

Pydantic leaves a field with a default out of a schema's `required` list.
That is right for requests, where the client may omit it, but wrong for
responses, which always contain it: the frontend's generated client
(ADR-0033, #34) would then type `log_tail` as possibly undefined. Response
models set `json_schema_serialization_defaults_required`, so FastAPI's
response schemas list every field as required. Request models stay plain
`BaseModel`.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict


class ResponseModel(BaseModel):
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)
