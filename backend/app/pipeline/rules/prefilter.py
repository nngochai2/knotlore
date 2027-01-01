"""Whether a line can start with an ID at all, asked before every word end of it
is tried (#222).

The pattern is loosened by dropping what only tests a position without taking
any text: `$`, `\\b` and the like, and lookarounds. Whatever the pattern matches
in the start of a line, the looser one can match the same way in the whole line,
so where it matches nothing there is no ID to look for.

That argument needs a whitelist, not a list of exceptions: anything not named
here, and any pattern this can't take apart, gets the full search.
"""

from __future__ import annotations

import importlib
import re
from functools import lru_cache
from typing import Any

# `re`'s own parser and compiler. They are private, so every use of them is
# inside `_looser`'s `try`: a Python that changes them costs speed, not results.
_compiler: Any = None
_constants: Any = None
_parser: Any = None
try:
    _compiler, _constants, _parser = (importlib.import_module(f"re.{name}") for name in ("_compiler", "_constants", "_parser"))
except ImportError:  # pragma: no cover - another Python
    pass


class _FullSearch(Exception):
    """The pattern has something the argument above doesn't cover."""


def may_start(id_re: re.Pattern[str], text: str) -> bool:
    """False only if `id_re` matches no start of `text`."""
    looser = _looser(id_re)
    return looser is None or looser.match(text) is not None


@lru_cache(maxsize=1024)
def _looser(id_re: re.Pattern[str]) -> re.Pattern[str] | None:
    """`id_re` without its position tests, or None if it is to be searched in
    full."""
    try:
        loosening = _Loosening()
        tree = loosening.sequence(_parse(id_re), at_start=True, at_end=True)
        # A lookaround or `\b` before the end may be what stops a repeat within
        # a repeat from taking exponential time.
        if loosening.dropped_early and _repeats_within_repeats(tree):
            return None
        looser: re.Pattern[str] = _compiler.compile(tree, id_re.flags)
        return looser
    except Exception:  # noqa: BLE001 - never an error in a run
        return None


def _parse(id_re: re.Pattern[str]) -> Any:
    return _parser.parse(id_re.pattern, id_re.flags)


class _Loosening:
    def __init__(self) -> None:
        # Whether something was dropped with more of the pattern after it.
        self.dropped_early = False

    def sequence(self, items: Any, at_start: bool, at_end: bool) -> Any:
        """`items` without position tests. `at_start`: nothing of the line has
        been taken before them; `at_end`: nothing of the pattern follows."""
        c = _constants
        tests = (c.AT, c.ASSERT, c.ASSERT_NOT)
        # Where only position tests are left, the pattern is at its end.
        last = len(items)
        while last and items[last - 1][0] in tests:
            last -= 1

        kept: list[tuple[Any, Any]] = []
        for number, (op, value) in enumerate(items):
            ends = at_end and number >= last - 1
            if op in (c.LITERAL, c.NOT_LITERAL, c.ANY, c.IN):
                at_start = False
            elif op in tests:
                # At the start of the line these look at the same characters in
                # a part of it as in all of it, so they stay.
                starts = (c.AT_BEGINNING, c.AT_BEGINNING_STRING, c.AT_BOUNDARY)
                if not (at_start and op is c.AT and value in starts):
                    if not (at_end and number >= last):
                        self.dropped_early = True
                    continue
            elif op is c.SUBPATTERN:
                group, add, remove, body = value
                value = (group, add, remove, self.sequence(body, at_start, ends))
                at_start = at_start and body.getwidth()[1] == 0
            elif op is c.BRANCH:
                unused, branches = value
                value = (unused, [self.sequence(branch, at_start, ends) for branch in branches])
                at_start = at_start and all(branch.getwidth()[1] == 0 for branch in branches)
            elif op in (c.MAX_REPEAT, c.MIN_REPEAT):
                low, high, body = value
                body = self.sequence(body, at_start=False, at_end=False)
                # Python stops a repeat that takes nothing, which could hide a way through.
                if high > 1 and body.getwidth()[0] == 0:
                    raise _FullSearch
                value = (low, high, body)
                at_start = False
            else:
                # Backreferences and conditionals depend on what was matched;
                # atomic groups and possessive repeats would be slow made plain.
                raise _FullSearch
            kept.append((op, value))
        return _parser.SubPattern(items.state, kept)


def _repeats_within_repeats(items: Any, inside: bool = False) -> bool:
    """Whether some repeat holds a choice: another repeat of no fixed count, or
    alternatives."""
    c = _constants
    for op, value in items:
        if op is c.SUBPATTERN:
            if _repeats_within_repeats(value[3], inside):
                return True
        elif op is c.BRANCH:
            if inside or any(_repeats_within_repeats(branch, inside) for branch in value[1]):
                return True
        elif op in (c.MAX_REPEAT, c.MIN_REPEAT):
            low, high, body = value
            if inside and low != high:
                return True
            if _repeats_within_repeats(body, inside or high > 1):
                return True
    return False
