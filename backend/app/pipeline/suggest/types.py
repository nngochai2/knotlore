"""What a config suggestion is made of (#153, ADR-0046)."""

from __future__ import annotations

import copy
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Suggestion:
    """One guess about the config, with what it is based on.

    `applied` guesses are already in the draft. The others are uncertain: the
    UI lists them unticked, and only a tick puts `value` at `path` (a list at
    `path` gains `value`, anything else is replaced by it)."""

    id: str
    label: str
    evidence: str
    applied: bool
    path: tuple[str, ...]
    value: Any
    # A layout's only, so that it can be judged before it is ticked (#184):
    # how many requirements it reads in the sample, a few of them, and their
    # ID prefixes, the most frequent first.
    sample_count: int = 0
    samples: tuple[Sample, ...] = ()
    prefixes: tuple[str, ...] = ()
    # Why it is offered unticked.
    doubt: str = ""
    # False when most of what it reads is more likely something else.
    likely: bool = True


@dataclass(frozen=True)
class Sample:
    """One requirement a layout reads in the sample."""

    id: str
    # Its start, if it is long.
    text: str
    words: int
    document: str


@dataclass(frozen=True)
class Finding:
    """Something in the folder the draft leaves out, and why.

    `reason` is `no_matching_type` (ADR-0002: it is never made a new type),
    `not_included` (something the draft doesn't read), `not_found` (nothing
    to base a guess on, so the default is kept), `unsupported` (the rules
    can't read it that way), `kept_as_written` (IDs no format can safely
    rewrite) or `left_as_status`."""

    subject: str
    reason: str
    evidence: str


@dataclass(frozen=True)
class Proposal:
    """What a source type's suggester proposes from what was read."""

    draft: dict[str, Any]
    suggestions: tuple[Suggestion, ...] = ()
    unmapped: tuple[Finding, ...] = ()


@dataclass(frozen=True)
class Limits:
    """How much of a folder one suggestion reads (#153: server settings)."""

    max_notes: int = 2000
    max_docx: int = 50
    seconds: float = 10.0


@dataclass(frozen=True)
class SuggestResult:
    source_type: str
    proposal: Proposal
    # Only part of the folder was read: a cap or the time limit was reached.
    sampled: bool
    # Documents read, and documents found.
    scanned: int
    found: int


_IN_ORDER = ("id_headers", "id_labels", "text_headers", "text_labels")


def canonical(value: Any) -> Any:
    """`value` with every mapping's keys sorted and every list sorted, so the
    same folder always gives the same draft, byte for byte. Lists of mappings
    sort by their `id`, then their JSON form."""
    if isinstance(value, dict):
        # A layout's header names are tried in order (ADR-0049), so theirs is kept.
        return {key: value[key] if key in _IN_ORDER else canonical(value[key]) for key in sorted(value)}
    if isinstance(value, (list, tuple)):
        items = [canonical(v) for v in value]
        return sorted(items, key=_sort_key)
    return value


def _sort_key(item: Any) -> tuple[str, str]:
    if isinstance(item, dict):
        return (str(item.get("id", "")), repr(item))
    return ("", repr(item) if not isinstance(item, str) else item)


def apply_suggestion(draft: dict[str, Any], suggestion: Suggestion) -> None:
    """Put a suggestion's value at its path in `draft`."""
    target: Any = draft
    for key in suggestion.path[:-1]:
        target = target.setdefault(key, {})
    last = suggestion.path[-1]
    if last == "layouts":
        # A draft starts without the list, and the first one makes it.
        target.setdefault(last, [])
    if isinstance(target.get(last), list) and not isinstance(suggestion.value, list):
        if suggestion.value not in target[last]:
            target[last].append(suggestion.value)
    else:
        target[last] = copy.deepcopy(suggestion.value)
