"""Traceability answers assembled from `GraphReader` rows (ADR-0038).

Stored edges give their own `via`. The links ADR-0036/0037 keep as
properties are joined here:
- `requirement_ids` → `REQUIREMENT.req_id`, exact match on the normalised ID;
- `attachment_md5s`/`attachment_names` → ingested documents, MD5 first, then file name;
- `parent_id`/`related_ids` → other work items in the same project.

And for Git commits (ADR-0048):
- `branch_requirement_ids` → `REQUIREMENT.req_id`, as above;
- `AB#<n>` in `issue_keys`/`branch_issue_keys` → every Azure DevOps work item
  `<n>`, in any project; any other key is unresolved.

Answers are bounded (ADR-0038's amendment). Links are followed from every
commit; only what is listed is cut, and each cut list says by how much.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal

from .graph import GraphReader, Row
from .kg import kg_schema
from .models import (
    Attachment,
    CodeRootCount,
    CommitRef,
    DocumentMatch,
    Edge,
    FileRef,
    FileTrace,
    FindResult,
    GetNodeResult,
    IssueDetail,
    IssueHistoryResult,
    IssueRef,
    NodeDetail,
    NodeRef,
    OverviewResult,
    ProjectCount,
    RepositoryCount,
    RequirementRef,
    Spec,
    TraceFileResult,
    TraceRequirementResult,
    Unresolved,
)

MAX_FIND_LIMIT = 100

DEFAULT_LIMIT = 50
MAX_LIMIT = 500
# `via` entries per link once an answer has more commits than it lists.
BOUNDED_VIA = 5
# Characters of a listed Git commit's message.
COMMENT_LIMIT = 200

# The properties that cite something, each with the parallel list of merges
# its entries came from, if it came from a branch name.
_REQUIREMENT_PROPS = (("requirement_ids", None), ("branch_requirement_ids", "branch_requirement_id_vias"))
_ISSUE_KEY_PROPS = (("issue_keys", None), ("branch_issue_keys", "branch_issue_key_vias"))

# Azure DevOps's own notation for one of its work items.
_AZURE_KEY = re.compile(r"AB#([1-9][0-9]{0,17})")


# ── labels for provenance ───────────────────────────────────────────────


def issue_label(props: Row) -> str:
    return f"work item {props.get('work_item_id')}"


def commit_label(props: Row) -> str:
    native_id = str(props.get("native_id") or props.get("id"))
    if props.get("vcs") == "git":
        return f"commit {native_id[:12]}"
    return f"changeset {native_id}"


def split_via(via: object) -> list[str]:
    """A stored edge's `via`: one source, or several joined with "; "."""
    return [part for part in str(via).split("; ") if part] if via else []


def _sort_key_native(props: Row) -> tuple[int, str]:
    native = str(props.get("native_id") or "")
    return (int(native), "") if native.isdigit() else (0, native)


def _committed_at(props: Row) -> float:
    """When, as a time: each Git commit has its own UTC offset. 0 if unknown."""
    try:
        when = datetime.fromisoformat(str(props.get("committed_at")))
    except ValueError:
        return 0.0
    return (when if when.tzinfo else when.replace(tzinfo=UTC)).timestamp()


def _newest_first(commits: Iterable[_Linked]) -> list[_Linked]:
    return sorted(
        commits,
        key=lambda e: (-_committed_at(e.props), _sort_key_native(e.props), str(e.props.get("repository")), str(e.props["id"])),
    )


def _citations(props: Row, properties: tuple[tuple[str, str | None], ...], label: str) -> Iterator[tuple[str, str]]:
    """Each value `props` cites, with the `via` that says where it was found."""
    for name, merges_name in properties:
        values = props.get(name) or []
        merges = (props.get(merges_name) or []) if merges_name else []
        for i, value in enumerate(values):
            merge = f": {merges[i]}" if i < len(merges) else ""
            yield str(value), f"{name} of {label}{merge}"


def azure_work_item_id(key: str) -> int | None:
    match = _AZURE_KEY.fullmatch(key)
    return int(match.group(1)) if match else None


def _short(comment: object) -> str | None:
    if comment is None:
        return None
    text = str(comment)
    return text if len(text) <= COMMENT_LIMIT else text[: COMMENT_LIMIT - 1].rstrip() + "…"


def _clamp(limit: int) -> int:
    return max(1, min(limit, MAX_LIMIT))


def _via_cap(commits: int, limit: int) -> int:
    """How many `via` entries to list per link. An answer that lists all its
    commits keeps up to `limit`; one that doesn't keeps a few."""
    return limit if commits <= limit else min(limit, BOUNDED_VIA)


def _via(via: Iterable[str], cap: int) -> tuple[list[str], int]:
    ordered = sorted(via)
    return ordered[:cap], max(0, len(ordered) - cap)


def loose_requirement_id(req_id: str) -> str:
    """Case, punctuation and zero-padding removed: only for suggestions,
    never for joining (ADR-0038)."""
    alnum = re.sub(r"[^0-9A-Za-z]", "", req_id).upper()
    return re.sub(r"\d+", lambda m: str(int(m.group())), alnum)


def normalise_path(path: str) -> str:
    """Lower-cased, forward slashes, no leading `./` or `/`. Source file
    identity is case-insensitive (TFVC), like the adapter's."""
    p = path.strip().replace("\\", "/")
    while p.startswith("./") or p.startswith("/"):
        p = p[2:] if p.startswith("./") else p[1:]
    return p.lower()


# ── accumulators: one entry per node, collecting every `via` ────────────


@dataclass
class _Linked:
    props: Row
    via: set[str] = field(default_factory=set)
    changes: set[str] = field(default_factory=set)
    # For a file: the ids of the nodes that changed it.
    sources: set[str] = field(default_factory=set)


class _Links:
    def __init__(self) -> None:
        self._by_id: dict[str, _Linked] = {}

    def add(self, props: Row, via: Iterable[str], change: object = None, source: object = None) -> None:
        entry = self._by_id.setdefault(str(props["id"]), _Linked(props))
        entry.via.update(via)
        if change:
            entry.changes.add(str(change))
        if source:
            entry.sources.add(str(source))

    def ids(self) -> list[str]:
        return list(self._by_id)

    def entries(self) -> list[_Linked]:
        return list(self._by_id.values())

    def __bool__(self) -> bool:
        return bool(self._by_id)


def _issue_refs(links: _Links, via_cap: int) -> list[IssueRef]:
    entries = sorted(links.entries(), key=lambda e: (str(e.props.get("project_url")), e.props.get("work_item_id") or 0))
    refs = []
    for e in entries:
        via, omitted = _via(e.via, via_cap)
        refs.append(
            IssueRef(
                id=e.props["id"],
                work_item_id=e.props.get("work_item_id"),
                project_url=e.props.get("project_url"),
                title=e.props.get("name"),
                kind=e.props.get("kind"),
                state=e.props.get("state"),
                via=via,
                via_omitted=omitted,
            )
        )
    return refs


def _newest_issues(links: _Links, limit: int, via_cap: int) -> tuple[list[IssueRef], int]:
    """Up to `limit` issues, keeping the highest work item ids."""
    refs = _issue_refs(links, via_cap)
    newest = sorted(refs, key=lambda r: r.work_item_id or 0, reverse=True)[:limit]
    kept = {r.id for r in newest}
    return [r for r in refs if r.id in kept], len(refs) - len(kept)


def _commit_refs(links: _Links, limit: int, via_cap: int) -> tuple[list[CommitRef], int]:
    """The newest `limit`: changesets by project and number, then Git commits,
    newest first (a SHA has no order)."""
    newest = _newest_first(links.entries())
    kept = newest[:limit]
    changesets = sorted(
        (e for e in kept if e.props.get("vcs") != "git"),
        key=lambda e: (str(e.props.get("project_url")), _sort_key_native(e.props)),
    )
    refs = []
    for e in changesets + [e for e in kept if e.props.get("vcs") == "git"]:
        via, omitted = _via(e.via, via_cap)
        comment = e.props.get("comment")
        refs.append(
            CommitRef(
                id=e.props["id"],
                vcs=e.props.get("vcs"),
                native_id=e.props.get("native_id"),
                project_url=e.props.get("project_url"),
                repository=e.props.get("repository"),
                author=e.props.get("author"),
                committed_at=e.props.get("committed_at"),
                comment=_short(comment) if e.props.get("vcs") == "git" else comment,
                via=via,
                via_omitted=omitted,
            )
        )
    return refs, len(newest) - len(kept)


def _file_refs(links: _Links, limit: int, via_cap: int, commits: _Links) -> tuple[list[FileRef], int]:
    """Up to `limit` files, keeping those the newest of `commits` changed."""
    by_path = sorted(links.entries(), key=lambda e: (str(e.props.get("code_root")), str(e.props.get("path"))))
    age = {e.props["id"]: i for i, e in enumerate(_newest_first(commits.entries()))}
    newest = sorted(by_path, key=lambda e: min((age.get(c, len(age)) for c in e.sources), default=len(age)))
    kept = {e.props["id"] for e in newest[:limit]}
    refs = []
    for e in by_path:
        if e.props["id"] in kept:
            via, omitted = _via(e.via, via_cap)
            refs.append(
                FileRef(
                    id=e.props["id"],
                    code_root=e.props.get("code_root"),
                    path=e.props.get("path"),
                    changes=sorted(e.changes),
                    via=via,
                    via_omitted=omitted,
                )
            )
    return refs, len(by_path) - len(refs)


def _spec(props: Row) -> Spec:
    return Spec(
        id=props["id"],
        title=props.get("name"),
        source_file=props.get("source_file"),
        source_doc=props.get("source_doc"),
    )


def node_ref(labels: list[str], props: Row) -> NodeRef:
    entity_types = set(kg_schema().ENTITY_TYPES)
    node_type = next((label for label in labels if label in entity_types), labels[0] if labels else None)
    return NodeRef(
        id=str(props.get("id")),
        type=node_type,
        name=props.get("name"),
        req_id=props.get("req_id"),
        work_item_id=props.get("work_item_id"),
        project_url=props.get("project_url"),
        vcs=props.get("vcs"),
        native_id=props.get("native_id"),
        repository=props.get("repository"),
        code_root=props.get("code_root"),
        path=props.get("path"),
        source_file=props.get("source_file"),
    )


def match_attachment(name: str, md5: str, documents: list[Row]) -> list[DocumentMatch]:
    """MD5 against the document's content hash first; the file name only
    when that finds nothing (or the hash is empty: over the size cap)."""
    if md5:
        by_md5 = [d for d in documents if d.get("content_hash") == md5]
        if by_md5:
            return [DocumentMatch(source_doc=d["source_doc"], source_file=d.get("source_file"), match="md5") for d in by_md5]
    return [
        DocumentMatch(source_doc=d["source_doc"], source_file=d.get("source_file"), match="filename")
        for d in documents
        if d.get("source_file") == name
    ]


def _attachments(props: Row) -> list[tuple[str, str]]:
    names = list(props.get("attachment_names") or [])
    md5s = list(props.get("attachment_md5s") or [])
    md5s += [""] * (len(names) - len(md5s))
    return list(zip(names, md5s))


class Traceability:
    def __init__(self, graph: GraphReader) -> None:
        self._graph = graph

    # ── shared joins ────────────────────────────────────────────────────

    def _requirements(
        self, cited: dict[str, set[str]], limit: int, via_cap: int
    ) -> tuple[list[RequirementRef], int, list[Unresolved]]:
        """Resolve requirement IDs (each with the vias that cited it) to
        their specs; IDs no spec defines become `unresolved`."""
        specs: dict[str, list[Spec]] = {}
        for row in self._graph.requirements(sorted(cited)):
            specs.setdefault(row["props"]["req_id"], []).append(_spec(row["props"]))
        resolved: list[RequirementRef] = []
        unresolved: list[Unresolved] = []
        for rid in sorted(cited):
            via, omitted = _via(cited[rid], via_cap)
            if rid in specs:
                resolved.append(RequirementRef(req_id=rid, specified_in=specs[rid], via=via, via_omitted=omitted))
            else:
                unresolved.append(Unresolved(kind="requirement", ref=rid, via=via, via_omitted=omitted))
        return resolved[:limit], max(0, len(resolved) - limit), unresolved

    @staticmethod
    def _cite(cited: dict[str, set[str]], props: Row, label: str) -> None:
        for rid, via in _citations(props, _REQUIREMENT_PROPS, label):
            cited.setdefault(rid, set()).add(via)

    def _join_issue_keys(self, commits: _Links, issues: _Links | None, via_cap: int) -> list[Unresolved]:
        """Follow the commits' issue keys: work items found are added to
        `issues` (if given), and keys with none are returned, those of the
        newest commits first."""
        keys: dict[str, set[str]] = {}
        for e in _newest_first(commits.entries()):
            for key, via in _citations(e.props, _ISSUE_KEY_PROPS, commit_label(e.props)):
                keys.setdefault(key, set()).add(via)
        ids = {key: wid for key in keys if (wid := azure_work_item_id(key)) is not None}
        found: dict[int, list[Row]] = {}
        if ids:
            for row in self._graph.azure_work_items(sorted(set(ids.values()))):
                found.setdefault(row["props"]["work_item_id"], []).append(row["props"])
        unresolved: list[Unresolved] = []
        for key, vias in keys.items():
            matches = found.get(ids[key], []) if key in ids else []
            if matches and issues is not None:
                for props in matches:
                    issues.add(props, vias)
            if not matches:
                listed, omitted = _via(vias, via_cap)
                unresolved.append(Unresolved(kind="issue", ref=key, via=listed, via_omitted=omitted))
        return unresolved

    def _commits_citing_work_items(self, issues: list[Row]) -> Iterator[tuple[Row, Row, set[str]]]:
        """(commit, work item, vias) for each commit that cites one of these
        Azure DevOps work items as `AB#<id>`."""
        by_key: dict[str, list[Row]] = {}
        for props in issues:
            if props.get("tracker") == "azure-devops" and props.get("work_item_id") is not None:
                by_key.setdefault(f"AB#{props['work_item_id']}", []).append(props)
        if not by_key:
            return
        for row in self._graph.commits_citing_keys(sorted(by_key)):
            commit = row["props"]
            for key, via in _citations(commit, _ISSUE_KEY_PROPS, commit_label(commit)):
                for issue in by_key.get(key, []):
                    yield commit, issue, {via}

    def _issues_attaching(self, specs: list[Spec]) -> _Links:
        """Issues with an attachment that resolves to one of the documents
        these specs come from, under the same MD5-first rule as
        `issue_history`: an attachment whose hash matches some other
        document doesn't fall back to its name."""
        spec_docs = {s.source_doc for s in specs if s.source_doc}
        spec_files = sorted({s.source_file for s in specs if s.source_file})
        if not spec_docs:
            return _Links()
        hashes = sorted(
            {str(d["content_hash"]) for d in self._graph.documents([], spec_files) if d["source_doc"] in spec_docs and d.get("content_hash")}
        )
        issues = self._graph.issues_attaching(hashes, spec_files)
        pairs = {row["props"]["id"]: _attachments(row["props"]) for row in issues}
        documents = self._graph.documents(
            sorted({md5 for ps in pairs.values() for _, md5 in ps if md5}),
            sorted({name for ps in pairs.values() for name, _ in ps}),
        )
        attached = _Links()
        for row in issues:
            for name, md5 in pairs[row["props"]["id"]]:
                for m in match_attachment(name, md5, documents):
                    if m.source_doc in spec_docs:
                        attached.add(row["props"], [f"attachment '{name}' ({m.match})"])
        return attached

    def _files_changed_by(self, node_ids: list[str]) -> _Links:
        files = _Links()
        for row in self._graph.changes_from(node_ids):
            files.add(row["file"], split_via(row["via"]), row["change"], row["from_id"])
        return files

    # ── tools ───────────────────────────────────────────────────────────

    def find(self, query: str, types: list[str] | None = None, limit: int = 20) -> FindResult:
        if types:
            unknown = sorted(set(types) - set(kg_schema().ENTITY_TYPES))
            if unknown:
                raise ValueError(f"unknown entity types {unknown}; known: {sorted(kg_schema().ENTITY_TYPES)}")
        if not query.strip():
            raise ValueError("query is empty; give a keyword, requirement ID, path or work item id")
        limit = max(1, min(limit, MAX_FIND_LIMIT))
        rows = self._graph.find(query.strip(), types or None, limit)
        return FindResult(query=query, matches=[node_ref(r["labels"], r["props"]) for r in rows])

    def trace_requirement(self, req_id: str, limit: int = DEFAULT_LIMIT) -> TraceRequirementResult:
        req_id = req_id.strip()
        limit = _clamp(limit)
        specs = [_spec(r["props"]) for r in self._graph.requirements([req_id])]

        issues, commits = _Links(), _Links()
        cited_by: set[str] = set()
        for label, links, describe in (("ISSUE", issues, issue_label), ("COMMIT", commits, commit_label)):
            for row in self._graph.citing(label, req_id):
                props = row["props"]
                found = [via for rid, via in _citations(props, _REQUIREMENT_PROPS, describe(props)) if rid == req_id]
                links.add(props, found)
                cited_by.update(found)
        issue_labels = {e.props["id"]: issue_label(e.props) for e in issues.entries()}
        for row in self._graph.commits_referencing(issues.ids()):
            commits.add(row["commit"], [f"references {issue_labels[row['issue_id']]}"])
        for commit, issue, vias in self._commits_citing_work_items([e.props for e in issues.entries()]):
            commits.add(commit, vias | {f"references {issue_label(issue)}"})

        via_cap = _via_cap(len(commits.ids()), limit)
        files = self._files_changed_by(issues.ids() + commits.ids())

        attached = self._issues_attaching(specs)

        unresolved: list[Unresolved] = []
        did_you_mean: list[str] = []
        if not specs:
            if cited_by:
                via, omitted = _via(cited_by, via_cap)
                unresolved.append(Unresolved(kind="requirement", ref=req_id, via=via, via_omitted=omitted))
            elif not issues:
                loose = loose_requirement_id(req_id)
                did_you_mean = sorted(r for r in self._graph.requirement_ids() if loose_requirement_id(r) == loose)
        unresolved += self._join_issue_keys(commits, None, via_cap)

        issue_refs, issues_omitted = _newest_issues(issues, limit, via_cap)
        commit_refs, commits_omitted = _commit_refs(commits, limit, via_cap)
        file_refs, files_omitted = _file_refs(files, limit, via_cap, commits)
        return TraceRequirementResult(
            req_id=req_id,
            specified_in=specs,
            issues=issue_refs,
            issues_omitted=issues_omitted,
            commits=commit_refs,
            commits_omitted=commits_omitted,
            files=file_refs,
            files_omitted=files_omitted,
            attached_to=_issue_refs(attached, via_cap),
            did_you_mean=did_you_mean,
            unresolved=unresolved[:limit],
            unresolved_omitted=max(0, len(unresolved) - limit),
        )

    def trace_file(self, path: str, code_root: str | None = None, limit: int = DEFAULT_LIMIT) -> TraceFileResult:
        limit = _clamp(limit)
        normalised = normalise_path(path)
        match: Literal["exact", "suffix"] = "exact"
        rows = self._graph.files(normalised, code_root, suffix=False) if normalised else []
        if not rows and normalised:
            match = "suffix"
            rows = self._graph.files(normalised, code_root, suffix=True)
        return TraceFileResult(
            path=path,
            files=[self._trace_one_file(r["props"], match, limit) for r in rows[:limit]],
            files_omitted=max(0, len(rows) - limit),
        )

    def _trace_one_file(self, file_props: Row, match: Literal["exact", "suffix"], limit: int) -> FileTrace:
        issues, commits = _Links(), _Links()
        for row in self._graph.changers_of(file_props["id"]):
            via = split_via(row["via"])
            if "ISSUE" in row["labels"]:
                issues.add(row["props"], via, row["change"])
            elif "COMMIT" in row["labels"]:
                commits.add(row["props"], via, row["change"])
        for row in self._graph.issues_referenced_by(commits.ids()):
            issues.add(row["issue"], split_via(row["via"]))
        via_cap = _via_cap(len(commits.ids()), limit)
        unresolved_keys = self._join_issue_keys(commits, issues, via_cap)

        cited: dict[str, set[str]] = {}
        for e in issues.entries():
            self._cite(cited, e.props, issue_label(e.props))
        for e in commits.entries():
            self._cite(cited, e.props, commit_label(e.props))
        requirements, requirements_omitted, unresolved = self._requirements(cited, limit, via_cap)
        unresolved += unresolved_keys

        issue_refs, issues_omitted = _newest_issues(issues, limit, via_cap)
        commit_refs, commits_omitted = _commit_refs(commits, limit, via_cap)
        return FileTrace(
            id=file_props["id"],
            code_root=file_props.get("code_root"),
            path=file_props.get("path"),
            match=match,
            issues=issue_refs,
            issues_omitted=issues_omitted,
            commits=commit_refs,
            commits_omitted=commits_omitted,
            requirements=requirements,
            requirements_omitted=requirements_omitted,
            unresolved=unresolved[:limit],
            unresolved_omitted=max(0, len(unresolved) - limit),
        )

    def issue_history(
        self, work_item_id: int, project_url: str | None = None, limit: int = DEFAULT_LIMIT
    ) -> IssueHistoryResult:
        rows = self._graph.issues(work_item_id, project_url or None)
        return IssueHistoryResult(
            work_item_id=work_item_id, matches=[self._issue_detail(r["props"], _clamp(limit)) for r in rows]
        )

    def _issue_detail(self, props: Row, limit: int) -> IssueDetail:
        project = props.get("project_url")
        wid = props.get("work_item_id")
        label = issue_label(props)
        unresolved: list[Unresolved] = []

        changesets = _Links()
        for row in self._graph.commits_referencing([props["id"]]):
            changesets.add(row["commit"], split_via(row["via"]))
        for commit, _issue, vias in self._commits_citing_work_items([props]):
            changesets.add(commit, vias)
        via_cap = _via_cap(len(changesets.ids()), limit)

        parent: IssueRef | None = None
        parent_id = props.get("parent_id")
        if parent_id is not None:
            found = self._graph.issues_in_project(project, [parent_id])
            if found:
                links = _Links()
                links.add(found[0]["props"], [f"parent_id of {label}"])
                parent = _issue_refs(links, via_cap)[0]
            else:
                unresolved.append(Unresolved(kind="work_item", ref=str(parent_id), via=[f"parent_id of {label}"]))

        children = _Links()
        if wid is not None:
            for row in self._graph.children(project, wid):
                children.add(row["props"], [f"parent_id of {issue_label(row['props'])}"])

        related = _Links()
        related_ids = list(props.get("related_ids") or [])
        found_related = {r["props"].get("work_item_id"): r["props"] for r in self._graph.issues_in_project(project, related_ids)}
        for rid in related_ids:
            if rid in found_related:
                related.add(found_related[rid], [f"related_ids of {label}"])
            else:
                unresolved.append(Unresolved(kind="work_item", ref=str(rid), via=[f"related_ids of {label}"]))
        if wid is not None:
            for row in self._graph.related_to(project, wid):
                related.add(row["props"], [f"related_ids of {issue_label(row['props'])}"])

        files = self._files_changed_by([props["id"], *changesets.ids()])

        diff_names = {
            via.removeprefix("attachment ")
            for row in self._graph.changes_from([props["id"]])
            for via in split_via(row["via"])
            if via.startswith("attachment ")
        }
        pairs = _attachments(props)
        documents = self._graph.documents(
            sorted({md5 for name, md5 in pairs if md5 and name not in diff_names}),
            sorted({name for name, _ in pairs if name not in diff_names}),
        )
        attachments: list[Attachment] = []
        for name, md5 in pairs:
            is_diff = name in diff_names
            matches = [] if is_diff else match_attachment(name, md5, documents)
            attachments.append(Attachment(name=name, md5=md5, is_diff=is_diff, documents=matches))
            if not is_diff and not matches:
                unresolved.append(Unresolved(kind="attachment", ref=name, via=[f"attachments of {label}"]))

        cited: dict[str, set[str]] = {}
        self._cite(cited, props, label)
        for e in changesets.entries():
            self._cite(cited, e.props, commit_label(e.props))
        requirements, requirements_omitted, unresolved_requirements = self._requirements(cited, limit, via_cap)
        unresolved = unresolved_requirements + unresolved + self._join_issue_keys(changesets, None, via_cap)

        changeset_refs, changesets_omitted = _commit_refs(changesets, limit, via_cap)
        file_refs, files_omitted = _file_refs(files, limit, via_cap, changesets)
        estimate = props.get("estimate")
        return IssueDetail(
            id=props["id"],
            work_item_id=wid,
            project_url=project,
            title=props.get("name"),
            kind=props.get("kind"),
            state=props.get("state"),
            area_path=props.get("area_path"),
            iteration_path=props.get("iteration_path"),
            estimate=estimate if isinstance(estimate, (int, float, str)) else None,
            description=props.get("description"),
            acceptance_criteria=props.get("acceptance_criteria"),
            parent=parent,
            children=_issue_refs(children, via_cap),
            related=_issue_refs(related, via_cap),
            changesets=changeset_refs,
            changesets_omitted=changesets_omitted,
            files=file_refs,
            files_omitted=files_omitted,
            attachments=attachments,
            requirements=requirements,
            requirements_omitted=requirements_omitted,
            unresolved=unresolved[:limit],
            unresolved_omitted=max(0, len(unresolved) - limit),
        )

    def get_node(self, node_id: str) -> GetNodeResult:
        row = self._graph.node(node_id)
        if row is None:
            return GetNodeResult(node=None)
        ref = node_ref(row["labels"], row["props"])
        edges = sorted(
            (
                Edge(
                    direction=e["direction"],
                    type=e["type"],
                    other=node_ref(e["other_labels"], e["other"]),
                    properties=_plain(e["props"]),
                )
                for e in self._graph.edges(node_id)
            ),
            key=lambda e: (e.direction, e.type, e.other.name or "", e.other.id),
        )
        return GetNodeResult(
            node=NodeDetail(id=ref.id, type=ref.type, labels=sorted(row["labels"]), properties=_plain(row["props"]), edges=edges)
        )

    def overview(self) -> OverviewResult:
        return OverviewResult(
            schema_version=kg_schema().SCHEMA_VERSION,
            graph_schema_versions=self._graph.schema_versions(),
            counts={r["label"]: r["count"] for r in self._graph.label_counts()},
            projects=[ProjectCount(**r) for r in self._graph.project_counts()],
            repositories=[RepositoryCount(**r) for r in self._graph.repository_counts()],
            code_roots=[CodeRootCount(**r) for r in self._graph.code_root_counts()],
        )


def _plain(props: dict[str, Any]) -> dict[str, Any]:
    """Neo4j temporal and spatial values aren't JSON; render them as text."""
    return {k: v if isinstance(v, (str, int, float, bool, list, type(None))) else str(v) for k, v in sorted(props.items())}
