"""Git history source adapter (spec §4.1, ADR-0048).

One document per commit, owning its `COMMIT` node and that commit's `CHANGES`
edges. `discover` does all the reading, so a repository that can't be read
fails before the pipeline removes anything; `load` and `extract` are pure.

`source_path` is a local clone or a bare repository. Nothing is written to it
and the network isn't used."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime, time
from typing import Any

from app.pipeline.sources.code_files import CodeRoots, FileChange, link_files
from app.pipeline.sources.git.branches import BranchReferences, Merge, branch_references, merged_branch
from app.pipeline.sources.git.config import GitConfig
from app.pipeline.sources.git.matching import (
    Matcher,
    PatternError,
    References,
    without_pull_request_numbers,
)
from app.pipeline.sources.git.repository import Change, Commit, CommitDetail, Repository, unavailable
from app.pipeline.sources.git.text import clean_line, clean_message
from app.pipeline.sources.ids import document_id, entry_id
from app.pipeline.types import Entity, ExtractionResult, LoadedDoc, SourceDoc

MESSAGE_LIMIT = 10_000
NAME_LIMIT = 72


@dataclass(frozen=True)
class _Commit:
    sha: str
    name: str
    author: str
    committed_at: str
    message: str
    references: References
    branch: BranchReferences
    changes: tuple[Change, ...]
    # Why it links no files where that isn't obvious, else None.
    warning: str | None


class GitSourceAdapter:
    source_type = "git"
    # Raise when the same repository and config give different output (#172).
    parser_version = 1
    # Which commits there are, never what one says (ADR-0048 section 1).
    unfingerprinted_settings = frozenset({"ref", "since", "max_commits"})
    # Every commit has the repository's path, so a preview names them by label.
    names_documents_by_label = True
    # The Instance's source key (ADR-0044), set by the pipeline.
    source_key = ""

    def __init__(self, config: GitConfig) -> None:
        self.config = config
        self._commits: dict[str, _Commit] = {}
        self._warnings: list[str] = []

    def run_warnings(self) -> list[str]:
        return list(self._warnings)

    # ── discover: everything is read here ────────────────────────────────

    def discover(self, source_path: str) -> list[SourceDoc]:
        """The commits in range, newest first."""
        self._commits, self._warnings = {}, []
        repository = Repository(source_path)
        if repository.is_partial_clone():
            raise unavailable(
                f"'{source_path}' is a partial clone, which lacks file contents. Clone it in full."
            )
        tip = repository.tip(self.config.ref)
        boundary = repository.shallow_boundary()
        history = repository.history(tip)
        selected = self._in_range(history)
        if boundary is not None:
            self._warnings.append(
                "This clone is shallow: its oldest commits link no files and no branch names are read. "
                "`git fetch --unshallow` fixes both."
            )

        with Matcher(self.config.issue_keys, self.config.requirement_id) as matcher:
            branches = {} if boundary is not None else self._branches(repository, tip, history, matcher)
            details = repository.details([c.sha for c in selected])
            # Merge commits and a shallow clone's oldest link no files.
            linked = [c.sha for c in selected if len(c.parents) < 2 and c.sha not in (boundary or ())]
            changes = repository.changes(linked)
            docs: list[SourceDoc] = []
            for commit in selected:
                read = self._read(
                    commit, details[commit.sha], branches.get(commit.sha), changes.get(commit.sha, []), matcher
                )
                doc_id = document_id(self.source_key, commit.sha)
                self._commits[doc_id] = read
                docs.append(
                    SourceDoc(
                        doc_id=doc_id,
                        path=source_path,
                        content_hash=self._content_hash(read, boundary is not None and commit.sha in boundary),
                        label=read.name,
                        id_name=commit.sha,
                    )
                )
        return docs

    def _in_range(self, history: list[Commit]) -> list[Commit]:
        """Those `since` and `max_commits` leave, newest committer date first.
        Filtered here: `rev-list --since` stops at the first older commit."""
        since = self.config.since
        earliest = None if since is None else datetime.combine(since, time(), UTC).timestamp()
        kept = [c for c in history if earliest is None or c.time >= earliest]
        kept.sort(key=lambda c: -c.time)  # stable: a child stays before its parents
        if len(kept) > self.config.max_commits:
            self._warnings.append(
                f"Only the newest {self.config.max_commits:,} commits were read (max_commits); "
                f"{len(kept) - self.config.max_commits:,} older ones are left out."
            )
        return kept[: self.config.max_commits]

    def _search(self, matcher: Matcher, text: str, sha: str) -> References:
        try:
            return matcher.find(text)
        except PatternError as exc:
            raise unavailable(
                f"The issue key and requirement ID patterns {exc}, on commit {sha[:12]}. "
                "Check the patterns and their formats."
            ) from exc

    def _branches(
        self, repository: Repository, tip: str, history: list[Commit], matcher: Matcher
    ) -> dict[str, BranchReferences]:
        if not self.config.branch_names:
            return {}
        subjects = repository.merge_subjects(tip)
        merges: list[Merge] = []
        for commit in history:
            # An octopus merge doesn't say which parent is which branch.
            if len(commit.parents) != 2:
                continue
            branch = merged_branch(subjects.get(commit.sha, ""))
            if branch is None:
                continue
            branch = clean_line(branch, 200)
            references = self._search(matcher, branch, commit.sha)
            if references != References():
                merges.append(Merge(commit.sha, branch, references))
        return branch_references(history, merges)

    def _read(
        self,
        commit: Commit,
        detail: CommitDetail,
        branch: BranchReferences | None,
        changes: list[Change],
        matcher: Matcher,
    ) -> _Commit:
        message = clean_message(detail.message, MESSAGE_LIMIT)
        subject = clean_line(message.split("\n", 1)[0])
        limit = self.config.max_files_per_commit
        warning = None
        if len(changes) > limit:
            warning = (
                f"Changes {len(changes):,} files, more than max_files_per_commit ({limit}), "
                "so none are linked."
            )
            changes = []
        return _Commit(
            sha=commit.sha,
            name=f"{commit.sha[:12]} {subject}"[:NAME_LIMIT].rstrip(),
            author=clean_line(detail.author, 200),
            committed_at=detail.committed_at,
            message=message,
            references=self._search(matcher, without_pull_request_numbers(message), commit.sha),
            branch=branch or BranchReferences(),
            changes=tuple(changes),
            warning=warning,
        )

    def _content_hash(self, commit: _Commit, at_boundary: bool) -> str:
        """The SHA, and a digest of what depends on the rest of the repository:
        an unshallowed clone's commits gain parents, and a commit gains a
        branch key when a later run sees the merge that brought it in."""
        derived: dict[str, object] = {}
        if at_boundary:
            derived["boundary"] = True
        if commit.branch != BranchReferences():
            derived["branch"] = [commit.branch.issue_keys, commit.branch.requirement_ids]
        if not derived:
            return commit.sha
        digest = hashlib.sha256(json.dumps(derived, sort_keys=True).encode()).hexdigest()[:16]
        return f"{commit.sha}:{digest}"

    # ── load, extract: pure, from what `discover` read ───────────────────

    def load(self, doc: SourceDoc) -> LoadedDoc:
        commit = self._commits[doc.doc_id]
        return LoadedDoc(doc=doc, content=commit.message, metadata={"commit": commit})

    def extract(self, loaded: LoadedDoc, config: Any) -> ExtractionResult:
        commit: _Commit = loaded.metadata["commit"]  # type: ignore[assignment]
        doc_id = loaded.doc.doc_id
        branch_keys = sorted(commit.branch.issue_keys)
        branch_requirements = sorted(commit.branch.requirement_ids)
        node = Entity(
            id=entry_id("COMMIT", doc_id, commit.sha),
            type="COMMIT",
            name=commit.name,
            origin="explicit",
            properties={
                "vcs": "git",
                "native_id": commit.sha,
                "repository": self.config.code_roots[0].name,
                "author": commit.author,
                "committed_at": commit.committed_at,
                "comment": commit.message,
                "issue_keys": list(commit.references.issue_keys),
                "requirement_ids": list(commit.references.requirement_ids),
                "branch_issue_keys": branch_keys,
                "branch_issue_key_vias": ["; ".join(commit.branch.issue_keys[k]) for k in branch_keys],
                "branch_requirement_ids": branch_requirements,
                "branch_requirement_id_vias": [
                    "; ".join(commit.branch.requirement_ids[k]) for k in branch_requirements
                ],
            },
        )
        entities, relationships, _unmapped = link_files(
            node.id, self._file_changes(commit), self._code_roots().resolve_repository_path
        )
        return ExtractionResult(
            doc_id=doc_id,
            content_hash=loaded.doc.content_hash,
            entities=(node, *entities),
            relationships=relationships,
            document_warning=commit.warning,
        )

    def _code_roots(self) -> CodeRoots:
        return CodeRoots(list(self.config.code_roots), diff_code_root=None)

    def _file_changes(self, commit: _Commit) -> list[FileChange]:
        via = f"commit {commit.sha[:12]}"
        roots = self._code_roots()
        found: list[FileChange] = []
        for change in commit.changes:
            if change.status == "R":
                old_linked = roots.resolve_repository_path(change.old_path) is not None
                new_linked = roots.resolve_repository_path(change.path) is not None
                # Out of every code root is a delete; into one, an add.
                if old_linked and new_linked:
                    found.append(FileChange(change.path, "rename", via, renamed_from=change.old_path))
                elif old_linked:
                    found.append(FileChange(change.old_path, "delete", via))
                else:
                    found.append(FileChange(change.path, "add", via))
            elif change.status == "D":
                found.append(FileChange(change.path, "delete", via))
            elif change.status in ("A", "C"):
                found.append(FileChange(change.path, "add", via))
            else:
                found.append(FileChange(change.path, "edit", via))
        return found
