"""One source file, one identity: code root + repo-relative path
(ADR-0035, ADR-0037), and the `CHANGES` edges into it. Every source that links
code uses this, so one file is one node whichever of them names it.

A TFVC changeset reports server paths (`$/Proj/Main/src/Foo.cs`), a
`tf diff` attachment the same, a git-style diff or a checkout repo-relative
paths (`src/Foo.cs`, after `diff.py` strips `a/`/`b/`), and Git history paths
in the repository (ADR-0048). The config's code roots fold all of them onto
one `ResolvedPath`. A path matches the longest configured prefix across all
roots, without case as TFVC compares; an attachment's repo-relative path
belongs to `diff_code_root`. Anything else is unmapped (`None`).
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Literal

from app.pipeline.types import Entity, Relationship

# A file changed twice between one source and target keeps one edge; the
# strongest kind wins (see `strongest`).
ChangeKind = Literal["add", "edit", "delete", "rename"]
_STRENGTH: dict[ChangeKind, int] = {"edit": 0, "rename": 1, "add": 2, "delete": 3}


def strongest(a: ChangeKind, b: ChangeKind) -> ChangeKind:
    return a if _STRENGTH[a] >= _STRENGTH[b] else b


def to_posix(path: str) -> str:
    return path.replace("\\", "/")


@dataclass(frozen=True)
class CodeRoot:
    name: str
    prefixes: tuple[str, ...]


@dataclass(frozen=True)
class ResolvedPath:
    root: str
    path: str


def _clean(path: str) -> str:
    path = to_posix(path)
    while path.startswith("./"):
        path = path[2:]
    return path.lstrip("/")


class CodeRoots:
    def __init__(self, roots: list[CodeRoot], diff_code_root: str | None) -> None:
        self._prefixes = sorted(
            ((to_posix(prefix), root.name) for root in roots for prefix in root.prefixes),
            key=lambda pair: len(pair[0]),
            reverse=True,
        )
        self._diff_code_root = diff_code_root

    def resolve_server_path(self, server_path: str) -> ResolvedPath | None:
        found = self._under_prefix(to_posix(server_path))
        if found is None:
            return None
        rest = _clean(found.path)
        return ResolvedPath(found.root, rest) if rest else None

    def resolve_repository_path(self, path: str) -> ResolvedPath | None:
        """A path as Git has it, whose prefixes are '' or end in '/'. A
        backslash there is part of a name, not a separator."""
        return self._under_prefix(path)

    def _under_prefix(self, path: str) -> ResolvedPath | None:
        folded = path.casefold()
        for prefix, root in self._prefixes:
            if folded.startswith(prefix.casefold()):
                rest = path[len(prefix) :]
                return ResolvedPath(root=root, path=rest) if rest else None
        return None

    def resolve_relative_path(self, path: str) -> ResolvedPath | None:
        """A diff or checkout path: a TFVC server path if it is one,
        otherwise repo-relative under `diff_code_root`."""
        if path.startswith("$/"):
            return self.resolve_server_path(path)
        if self._diff_code_root is None:
            return None
        relative = _clean(path)
        return ResolvedPath(root=self._diff_code_root, path=relative) if relative else None


def node_id(*parts: object) -> str:
    return hashlib.sha1("::".join(str(p) for p in parts).encode()).hexdigest()[:16]


def source_file_node_id(resolved: ResolvedPath) -> str:
    # TFVC paths are case-insensitive, so file identity is too.
    return node_id("SOURCE_FILE", resolved.root, resolved.path.casefold())


@dataclass(frozen=True)
class FileChange:
    """One source names one file as changed: a changeset entry, a diff header
    or a Git commit's, before code-root resolution."""

    raw_path: str
    change: ChangeKind
    via: str
    # The old path, where this is a rename and the source says it.
    renamed_from: str = ""


@dataclass
class _FileLink:
    resolved: ResolvedPath
    change: ChangeKind
    raw_path: str
    vias: set[str] = field(default_factory=set)
    renamed_from: str = ""


def link_files(
    from_id: str,
    changes: Iterable[FileChange],
    resolve: Callable[[str], ResolvedPath | None],
) -> tuple[tuple[Entity, ...], tuple[Relationship, ...], int]:
    """`SOURCE_FILE` nodes and one `CHANGES` edge per file from `from_id`,
    plus how many paths matched no code root. The sink MERGEs an edge on
    (from, type, to), so several sources of one link share it: the edge
    lists every `via` and keeps the strongest change kind."""
    links: dict[str, _FileLink] = {}
    unmapped = 0
    for change in changes:
        resolved = resolve(change.raw_path)
        if resolved is None:
            unmapped += 1
            continue
        file_id = source_file_node_id(resolved)
        link = links.get(file_id)
        if link is None:
            links[file_id] = _FileLink(
                resolved, change.change, change.raw_path, {change.via}, change.renamed_from
            )
        else:
            link.change = strongest(link.change, change.change)
            link.vias.add(change.via)
            link.renamed_from = link.renamed_from or change.renamed_from

    entities: list[Entity] = []
    relationships: list[Relationship] = []
    for file_id, link in sorted(links.items(), key=lambda kv: (kv[1].resolved.root, kv[1].resolved.path)):
        entities.append(
            Entity(
                id=file_id,
                type="SOURCE_FILE",
                name=link.resolved.path,
                origin="explicit",
                properties={"code_root": link.resolved.root, "path": link.resolved.path},
            )
        )
        relationships.append(
            Relationship(
                from_id=from_id,
                to_id=file_id,
                type="CHANGES",
                origin="explicit",
                properties={
                    "via": "; ".join(sorted(link.vias)),
                    "change": link.change,
                    "raw_path": link.raw_path,
                    **({"renamed_from": link.renamed_from} if link.renamed_from else {}),
                },
            )
        )
    return tuple(entities), tuple(relationships), unmapped
