"""Finding issue keys and requirement IDs (ADR-0048 sections 3 and 4).

The patterns are the user's, and Python can't interrupt a regular expression
that backtracks for ever, nor run anything else meanwhile. So the matching runs
in a process of its own, which is stopped if one text takes too long, and the
run says which commit it was on."""

from __future__ import annotations

import multiprocessing
import re
from dataclasses import dataclass
from multiprocessing.connection import Connection
from types import TracebackType
from typing import Any

from app.pipeline.rules.engine import format_requirement_id
from app.pipeline.sources.git.config import PatternRule

# Seconds for one commit's message or one branch name.
TIME_LIMIT = 5.0
_START_LIMIT = 60.0

_SQUASH_SUFFIX = re.compile(r" \(#\d+\)$")
_PULL_REQUEST = re.compile(r"Merge pull request #\d+|\(pull request #\d+\)")


@dataclass(frozen=True)
class References:
    issue_keys: tuple[str, ...] = ()
    requirement_ids: tuple[str, ...] = ()


def without_pull_request_numbers(message: str) -> str:
    """A pull request number is not an issue key."""
    subject, newline, body = message.partition("\n")
    return _PULL_REQUEST.sub("", _SQUASH_SUFFIX.sub("", subject.rstrip()) + newline + body)


def find_references(
    text: str, issue_keys: tuple[PatternRule, ...], requirement_id: PatternRule | None
) -> References:
    taken: list[tuple[int, int]] = []
    requirements: set[str] = set()
    if requirement_id is not None:
        for match in requirement_id.compile().finditer(text):
            if match.end() > match.start():
                taken.append(match.span())
                requirements.add(format_requirement_id(match, requirement_id.format))
    keys: set[str] = set()
    for rule in issue_keys:
        for match in rule.compile().finditer(text):
            start, end = match.span()
            # Text that is a requirement ID is not also an issue key.
            if end == start or any(start < b and a < end for a, b in taken):
                continue
            written = format_requirement_id(match, rule.format) if rule.format else match.group(0)
            keys.add(written.upper())
    return References(tuple(sorted(keys)), tuple(sorted(requirements)))


def _serve(
    connection: Connection, issue_keys: tuple[PatternRule, ...], requirement_id: PatternRule | None
) -> None:
    connection.send(None)
    while True:
        text = connection.recv()
        if text is None:
            return
        try:
            connection.send(find_references(text, issue_keys, requirement_id))
        except Exception as exc:
            connection.send(f"{type(exc).__name__}: {exc}")


class PatternError(Exception):
    """The patterns can't be applied to a text: too slow, or a bad format."""


class Matcher:
    """`find_references` with a time limit. Use as a context manager."""

    def __init__(self, issue_keys: tuple[PatternRule, ...], requirement_id: PatternRule | None) -> None:
        self._rules = (issue_keys, requirement_id)
        self._process: Any = None
        self._connection: Connection | None = None

    def __enter__(self) -> Matcher:
        return self

    def __exit__(
        self, kind: type[BaseException] | None, value: BaseException | None, trace: TracebackType | None
    ) -> None:
        self.close()

    def _start(self) -> Connection:
        # Spawned, not forked: the server has threads.
        context = multiprocessing.get_context("spawn")
        ours, theirs = context.Pipe()
        self._process = context.Process(target=_serve, args=(theirs, *self._rules), daemon=True)
        self._process.start()
        theirs.close()
        self._connection = ours
        self._receive(_START_LIMIT, "to start")
        return ours

    def _receive(self, limit: float, doing: str) -> Any:
        assert self._connection is not None
        if not self._connection.poll(limit):
            self.close(kill=True)
            raise PatternError(f"took more than {limit:g} s {doing}")
        try:
            return self._connection.recv()
        except EOFError as exc:
            self.close(kill=True)
            raise PatternError(f"stopped unexpectedly {doing}") from exc

    def find(self, text: str) -> References:
        if self._rules == ((), None):
            return References()
        connection = self._connection or self._start()
        connection.send(text)
        answer = self._receive(TIME_LIMIT, "to search it")
        if isinstance(answer, str):
            raise PatternError(f"failed: {answer}")
        assert isinstance(answer, References)
        return answer

    def close(self, *, kill: bool = False) -> None:
        process, connection = self._process, self._connection
        self._process = self._connection = None
        if connection is not None:
            if not kill:
                try:
                    connection.send(None)
                except OSError:
                    pass
            connection.close()
        if process is not None:
            if not kill:
                process.join(1)
            if process.is_alive():
                process.kill()
                process.join()
