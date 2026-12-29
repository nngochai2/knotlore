"""Branch keys, which come from the subjects of merge commits (ADR-0048
section 4): Git records no branch on a commit."""

from __future__ import annotations

import heapq
import re
from collections.abc import Sequence
from dataclasses import dataclass, field

from app.pipeline.sources.git.matching import References
from app.pipeline.sources.git.repository import Commit

# Only the source branch is read, never the `into` part.
_SUBJECTS = (
    re.compile(r"Merge branch '(?P<branch>[^']+)'(?: of \S+)?(?: into \S+)?"),
    re.compile(r"Merge remote-tracking branch '(?:refs/remotes/)?origin/(?P<branch>[^']+)'(?: into \S+)?"),
    re.compile(r"Merge pull request #\d+ from [^/\s]+/(?P<branch>\S+)"),
)


def merged_branch(subject: str) -> str | None:
    for form in _SUBJECTS:
        match = form.fullmatch(subject.strip())
        if match:
            return match["branch"]
    return None


@dataclass(frozen=True)
class Merge:
    sha: str
    branch: str
    # What the branch name holds.
    references: References


@dataclass
class BranchReferences:
    """A commit's keys from branch names: each with the merges it came from."""

    issue_keys: dict[str, list[str]] = field(default_factory=dict)
    requirement_ids: dict[str, list[str]] = field(default_factory=dict)


def _brought_in(history: Sequence[Commit], position: dict[str, int], first: str, second: str) -> list[int]:
    """The commits reachable from `second` and not from `first`, as positions
    in `history`, which lists each commit before its parents."""
    ours, theirs = 1, 2
    flags: dict[int, int] = {}
    queue: list[int] = []
    # Queued commits not yet known to be reachable from `first`.
    open_count = 0

    def reach(sha: str, flag: int) -> None:
        nonlocal open_count
        at = position.get(sha)
        if at is None:
            return
        before = flags.get(at, 0)
        if not before:
            heapq.heappush(queue, at)
            open_count += not flag & ours
        elif not before & ours and flag & ours:
            open_count -= 1
        flags[at] = before | flag

    reach(first, ours)
    reach(second, theirs)
    found: list[int] = []
    while open_count:
        at = heapq.heappop(queue)
        flag = flags[at]
        if not flag & ours:
            open_count -= 1
            found.append(at)
        for parent in history[at].parents:
            reach(parent, flag)
    return found


def branch_references(history: Sequence[Commit], merges: Sequence[Merge]) -> dict[str, BranchReferences]:
    """By commit. `merges` are the two-parent merges whose branch holds a key."""
    position = {commit.sha: at for at, commit in enumerate(history)}
    found: dict[str, BranchReferences] = {}
    # Which merges a commit already has keys of each kind from.
    sources: dict[tuple[str, str], set[str]] = {}
    # Oldest first, so a merge in another's history is done before it.
    for merge in sorted(merges, key=lambda m: position[m.sha], reverse=True):
        first, second = history[position[merge.sha]].parents
        brought = [history[at].sha for at in _brought_in(history, position, first, second)]
        within = set(brought)
        via = f"merge {merge.sha[:12]} ({merge.branch})"
        for kind, keys in (
            ("issue_keys", merge.references.issue_keys),
            ("requirement_ids", merge.references.requirement_ids),
        ):
            if not keys:
                continue
            for sha in brought:
                # The innermost keyed merge wins. An earlier one is in this
                # one's history exactly when this one brought it in too.
                earlier = sources.setdefault((sha, kind), set())
                if earlier & within:
                    continue
                earlier.add(merge.sha)
                values: dict[str, list[str]] = getattr(found.setdefault(sha, BranchReferences()), kind)
                for key in keys:
                    values.setdefault(key, []).append(via)
    return found
