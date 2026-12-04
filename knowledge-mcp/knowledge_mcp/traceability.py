"""Traceability answers assembled from `GraphReader` rows (ADR-0038).

Stored edges give their own `via`. The links ADR-0036/0037 keep as
properties are joined here:
- `requirement_ids` → `REQUIREMENT.req_id`, exact match on the normalised ID;
- `attachment_md5s`/`attachment_names` → ingested documents, MD5 first, then file name;
- `parent_id`/`related_ids` → other work items in the same project.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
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
    RequirementRef,
    Spec,
    TraceFileResult,
    TraceRequirementResult,
    Unresolved,
)

MAX_FIND_LIMIT = 100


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


class _Links:
    def __init__(self) -> None:
        self._by_id: dict[str, _Linked] = {}

    def add(self, props: Row, via: Iterable[str], change: object = None) -> None:
        entry = self._by_id.setdefault(str(props["id"]), _Linked(props))
        entry.via.update(via)
        if change:
            entry.changes.add(str(change))

    def ids(self) -> list[str]:
        return list(self._by_id)

    def entries(self) -> list[_Linked]:
        return list(self._by_id.values())

    def __bool__(self) -> bool:
        return bool(self._by_id)


def _issue_refs(links: _Links) -> list[IssueRef]:
    entries = sorted(links.entries(), key=lambda e: (str(e.props.get("project_url")), e.props.get("work_item_id") or 0))
    return [
        IssueRef(
            id=e.props["id"],
            work_item_id=e.props.get("work_item_id"),
            project_url=e.props.get("project_url"),
            title=e.props.get("name"),
            kind=e.props.get("kind"),
            state=e.props.get("state"),
            via=sorted(e.via),
        )
        for e in entries
    ]


def _commit_refs(links: _Links) -> list[CommitRef]:
    entries = sorted(links.entries(), key=lambda e: (str(e.props.get("project_url")), _sort_key_native(e.props)))
    return [
        CommitRef(
            id=e.props["id"],
            vcs=e.props.get("vcs"),
            native_id=e.props.get("native_id"),
            project_url=e.props.get("project_url"),
            author=e.props.get("author"),
            committed_at=e.props.get("committed_at"),
            comment=e.props.get("comment"),
            via=sorted(e.via),
        )
        for e in entries
    ]


def _file_refs(links: _Links) -> list[FileRef]:
    entries = sorted(links.entries(), key=lambda e: (str(e.props.get("code_root")), str(e.props.get("path"))))
    return [
        FileRef(
            id=e.props["id"],
            code_root=e.props.get("code_root"),
            path=e.props.get("path"),
            changes=sorted(e.changes),
            via=sorted(e.via),
        )
        for e in entries
    ]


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

    def _requirements(self, cited: dict[str, set[str]]) -> tuple[list[RequirementRef], list[Unresolved]]:
        """Resolve requirement IDs (each with the vias that cited it) to
        their specs; IDs no spec defines become `unresolved`."""
        specs: dict[str, list[Spec]] = {}
        for row in self._graph.requirements(sorted(cited)):
            specs.setdefault(row["props"]["req_id"], []).append(_spec(row["props"]))
        resolved = [
            RequirementRef(req_id=rid, specified_in=specs[rid], via=sorted(cited[rid])) for rid in sorted(cited) if rid in specs
        ]
        unresolved = [
            Unresolved(kind="requirement", ref=rid, via=sorted(cited[rid])) for rid in sorted(cited) if rid not in specs
        ]
        return resolved, unresolved

    @staticmethod
    def _cite(cited: dict[str, set[str]], props: Row, label: str) -> None:
        for rid in props.get("requirement_ids") or []:
            cited.setdefault(str(rid), set()).add(f"requirement_ids of {label}")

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
            files.add(row["file"], split_via(row["via"]), row["change"])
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

    def trace_requirement(self, req_id: str) -> TraceRequirementResult:
        req_id = req_id.strip()
        specs = [_spec(r["props"]) for r in self._graph.requirements([req_id])]

        issues, commits = _Links(), _Links()
        for row in self._graph.citing("ISSUE", req_id):
            issues.add(row["props"], [f"requirement_ids of {issue_label(row['props'])}"])
        for row in self._graph.citing("COMMIT", req_id):
            commits.add(row["props"], [f"requirement_ids of {commit_label(row['props'])}"])
        issue_labels = {e.props["id"]: issue_label(e.props) for e in issues.entries()}
        for row in self._graph.commits_referencing(issues.ids()):
            commits.add(row["commit"], [f"references {issue_labels[row['issue_id']]}"])

        files = self._files_changed_by(issues.ids() + commits.ids())

        attached = self._issues_attaching(specs)

        unresolved: list[Unresolved] = []
        did_you_mean: list[str] = []
        if not specs:
            cited_by = sorted(
                {v for e in issues.entries() for v in e.via} | {v for e in commits.entries() for v in e.via if v.startswith("requirement_ids")}
            )
            if cited_by:
                unresolved.append(Unresolved(kind="requirement", ref=req_id, via=cited_by))
            elif not issues:
                loose = loose_requirement_id(req_id)
                did_you_mean = sorted(r for r in self._graph.requirement_ids() if loose_requirement_id(r) == loose)

        return TraceRequirementResult(
            req_id=req_id,
            specified_in=specs,
            issues=_issue_refs(issues),
            commits=_commit_refs(commits),
            files=_file_refs(files),
            attached_to=_issue_refs(attached),
            did_you_mean=did_you_mean,
            unresolved=unresolved,
        )

    def trace_file(self, path: str, code_root: str | None = None) -> TraceFileResult:
        normalised = normalise_path(path)
        match: Literal["exact", "suffix"] = "exact"
        rows = self._graph.files(normalised, code_root, suffix=False) if normalised else []
        if not rows and normalised:
            match = "suffix"
            rows = self._graph.files(normalised, code_root, suffix=True)
        return TraceFileResult(path=path, files=[self._trace_one_file(r["props"], match) for r in rows])

    def _trace_one_file(self, file_props: Row, match: Literal["exact", "suffix"]) -> FileTrace:
        issues, commits = _Links(), _Links()
        for row in self._graph.changers_of(file_props["id"]):
            via = split_via(row["via"])
            if "ISSUE" in row["labels"]:
                issues.add(row["props"], via, row["change"])
            elif "COMMIT" in row["labels"]:
                commits.add(row["props"], via, row["change"])
        for row in self._graph.issues_referenced_by(commits.ids()):
            issues.add(row["issue"], split_via(row["via"]))

        cited: dict[str, set[str]] = {}
        for e in issues.entries():
            self._cite(cited, e.props, issue_label(e.props))
        for e in commits.entries():
            self._cite(cited, e.props, commit_label(e.props))
        requirements, unresolved = self._requirements(cited)

        return FileTrace(
            id=file_props["id"],
            code_root=file_props.get("code_root"),
            path=file_props.get("path"),
            match=match,
            issues=_issue_refs(issues),
            commits=_commit_refs(commits),
            requirements=requirements,
            unresolved=unresolved,
        )

    def issue_history(self, work_item_id: int, project_url: str | None = None) -> IssueHistoryResult:
        rows = self._graph.issues(work_item_id, project_url or None)
        return IssueHistoryResult(work_item_id=work_item_id, matches=[self._issue_detail(r["props"]) for r in rows])

    def _issue_detail(self, props: Row) -> IssueDetail:
        project = props.get("project_url")
        wid = props.get("work_item_id")
        label = issue_label(props)
        unresolved: list[Unresolved] = []

        parent: IssueRef | None = None
        parent_id = props.get("parent_id")
        if parent_id is not None:
            found = self._graph.issues_in_project(project, [parent_id])
            if found:
                links = _Links()
                links.add(found[0]["props"], [f"parent_id of {label}"])
                parent = _issue_refs(links)[0]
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

        changesets = _Links()
        for row in self._graph.commits_referencing([props["id"]]):
            changesets.add(row["commit"], split_via(row["via"]))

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
        requirements, unresolved_requirements = self._requirements(cited)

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
            children=_issue_refs(children),
            related=_issue_refs(related),
            changesets=_commit_refs(changesets),
            files=_file_refs(files),
            attachments=attachments,
            requirements=requirements,
            unresolved=unresolved_requirements + unresolved,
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
            code_roots=[CodeRootCount(**r) for r in self._graph.code_root_counts()],
        )


def _plain(props: dict[str, Any]) -> dict[str, Any]:
    """Neo4j temporal and spatial values aren't JSON; render them as text."""
    return {k: v if isinstance(v, (str, int, float, bool, list, type(None))) else str(v) for k, v in sorted(props.items())}
