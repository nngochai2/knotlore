"""What a document was last read with, apart from its own content (spec §6.1,
ADR-0020 amendment, #172): the source's parsed config and its parser version.
`Pipeline.run` records it per document and reads the document again when it
differs."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Collection, Mapping
from dataclasses import fields, is_dataclass


def config_fingerprint(config: object, parser_version: int, leave_out: Collection[str] = ()) -> str:
    """Taken from the parsed config, so comments, key order and a default
    written out change nothing. Nor does the config's own `name`, which only
    labels it; the names of rules inside it do count. List order counts.

    `leave_out` names further top-level settings that change nothing a document
    says (a source's `unfingerprinted_settings`)."""
    parsed = _plain(config)
    if isinstance(parsed, dict):
        for setting in ("name", *leave_out):
            parsed.pop(setting, None)
    canonical = json.dumps([parser_version, parsed], sort_keys=True, default=str)
    return hashlib.sha256(canonical.encode()).hexdigest()


def _plain(value: object) -> object:
    """`value` as JSON can write it: dataclasses and mappings as dicts with
    text keys (YAML also allows numbers), sequences as lists."""
    if is_dataclass(value) and not isinstance(value, type):
        return {f.name: _plain(getattr(value, f.name)) for f in fields(value)}
    if isinstance(value, Mapping):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    return value
