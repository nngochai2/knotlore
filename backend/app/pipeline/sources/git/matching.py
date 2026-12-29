"""Finding issue keys and requirement IDs (ADR-0048 sections 3 and 4).

The patterns are the user's, and Python can't interrupt a regular expression
that backtracks for ever, nor run anything else meanwhile. So the matching runs
in a Python process of its own, which is stopped if one text takes too long, and
the run says which commit it was on. Lines of JSON go each way. It isn't
`multiprocessing`, whose child runs the caller's main script again."""

from __future__ import annotations

import json
import os
import queue
import re
import subprocess
import sys
import threading
import time
from dataclasses import asdict, dataclass
from types import TracebackType
from typing import IO, Any

from app.pipeline.rules.engine import format_requirement_id
from app.pipeline.sources.git.config import PatternRule

# Seconds for one commit's message or one branch name.
TIME_LIMIT = 5.0
# Seconds for all of a run's, for patterns that are slow on every one.
TOTAL_LIMIT = 300.0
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


_BOOTSTRAP = (
    "import json, sys; sys.path[:] = json.loads(sys.argv[1]); "
    "from app.pipeline.sources.git.matching import serve; serve()"
)


def serve() -> None:
    """The matching process: the rules on the first line, then a text a line."""
    rules = json.loads(sys.stdin.readline())
    issue_keys = tuple(PatternRule(**rule) for rule in rules["issue_keys"])
    requirement = rules["requirement_id"]
    requirement_id = None if requirement is None else PatternRule(**requirement)
    print("{}", flush=True)
    for line in sys.stdin:
        try:
            found = find_references(json.loads(line), issue_keys, requirement_id)
            answer: dict[str, Any] = asdict(found)
        except Exception as exc:
            answer = {"error": f"{type(exc).__name__}: {exc}"}
        print(json.dumps(answer), flush=True)


def _collect(output: IO[str], answers: queue.Queue[str]) -> None:
    # A thread, because Windows can't wait on a pipe with a time limit. It
    # closes the pipe, which ends when the process does.
    with output:
        for line in output:
            answers.put(line)
    answers.put("")


class PatternError(Exception):
    """The patterns can't be applied to a text: too slow, or a bad format."""


class Matcher:
    """`find_references` with a time limit. Use as a context manager."""

    def __init__(self, issue_keys: tuple[PatternRule, ...], requirement_id: PatternRule | None) -> None:
        self._issue_keys = issue_keys
        self._requirement_id = requirement_id
        self._process: subprocess.Popen[str] | None = None
        self._answers: queue.Queue[str] = queue.Queue()
        self._spent = 0.0

    def __enter__(self) -> Matcher:
        return self

    def __exit__(
        self, kind: type[BaseException] | None, value: BaseException | None, trace: TracebackType | None
    ) -> None:
        self.close()

    def _start(self) -> subprocess.Popen[str]:
        path = json.dumps([os.path.abspath(entry) for entry in sys.path])
        process = subprocess.Popen(
            [sys.executable, "-c", _BOOTSTRAP, path],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            encoding="utf-8",
        )
        self._process = process
        assert process.stdout is not None
        threading.Thread(target=_collect, args=(process.stdout, self._answers), daemon=True).start()
        requirement = self._requirement_id
        self._send(
            {
                "issue_keys": [asdict(rule) for rule in self._issue_keys],
                "requirement_id": None if requirement is None else asdict(requirement),
            }
        )
        self._receive(_START_LIMIT, "to start")
        return process

    def _send(self, message: object) -> None:
        assert self._process is not None and self._process.stdin is not None
        try:
            self._process.stdin.write(json.dumps(message) + "\n")
            self._process.stdin.flush()
        except OSError as exc:
            self.close()
            raise PatternError("stopped unexpectedly") from exc

    def _receive(self, limit: float, doing: str) -> dict[str, Any]:
        try:
            line = self._answers.get(timeout=limit)
        except queue.Empty as exc:
            self.close()
            raise PatternError(f"took more than {limit:g} s {doing}") from exc
        if not line:
            self.close()
            raise PatternError(f"stopped unexpectedly {doing}")
        answer: dict[str, Any] = json.loads(line)
        return answer

    def find(self, text: str) -> References:
        if not self._issue_keys and self._requirement_id is None:
            return References()
        if self._process is None:
            self._start()
        started = time.perf_counter()  # monotonic() is coarse on Windows
        self._send(text)
        answer = self._receive(TIME_LIMIT, "to search it")
        self._spent += time.perf_counter() - started
        if self._spent > TOTAL_LIMIT:
            raise PatternError(f"took more than {TOTAL_LIMIT:g} s in all")
        if "error" in answer:
            raise PatternError(f"failed: {answer['error']}")
        return References(tuple(answer["issue_keys"]), tuple(answer["requirement_ids"]))

    def close(self) -> None:
        """Stops the process, which keeps nothing."""
        process, self._process = self._process, None
        if process is None:
            return
        process.kill()
        process.wait()
        if process.stdin is not None:
            try:
                process.stdin.close()
            except OSError:
                pass
        self._answers = queue.Queue()
