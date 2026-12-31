"""How requirement text is shown as an example (#184): clipped, with its word
count, and examples taken from each document in turn."""

from __future__ import annotations

from collections.abc import Iterable
from itertools import zip_longest
from typing import TypeVar

TEXT_LENGTH = 300

_T = TypeVar("_T")


def clip(text: str) -> str:
    """The start of `text`, marked with `…` if there is more."""
    return text if len(text) <= TEXT_LENGTH else f"{text[:TEXT_LENGTH].rstrip()}…"


def word_count(text: str) -> int:
    return len(text.split())


def in_turn(groups: Iterable[list[_T]], limit: int) -> list[_T]:
    """The first of each group, then the second of each, up to `limit`."""
    taken: list[_T] = []
    for round_ in zip_longest(*groups):
        for item in round_:
            if item is not None and len(taken) < limit:
                taken.append(item)
        if len(taken) >= limit:
            break
    return taken
