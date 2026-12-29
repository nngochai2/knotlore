"""The tools' structured output (ADR-0038).

Every link carries `via`: where it came from. A stored edge contributes its
own `via` (`changeset 2001`, `attachment fix-101.diff`). A link joined at
query time says which property made it (`requirement_ids of work item
101`). A link that should exist but doesn't is listed in `unresolved`.

Lists are bounded by a tool's `limit`; each `*_omitted` field says how many
entries of the list it is named after were left out.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class NodeRef(BaseModel):
    """A short reference to any node; the keys that apply to its type are set."""

    id: str
    type: str | None
    name: str | None = None
    req_id: str | None = None
    work_item_id: int | None = None
    project_url: str | None = None
    vcs: str | None = None
    native_id: str | None = None
    repository: str | None = None
    code_root: str | None = None
    path: str | None = None
    source_file: str | None = None


class Unresolved(BaseModel):
    """A link the source names but the graph can't follow: a requirement ID
    no spec defines, an attachment that matches no ingested document, a work
    item that isn't in the graph, or an issue key (`ABC-1`, `#12`, `AB#12`)
    in a commit that matches no ingested issue."""

    kind: Literal["requirement", "attachment", "work_item", "issue"]
    ref: str
    via: list[str]
    via_omitted: int = 0


class Spec(BaseModel):
    """A `REQUIREMENT` node: where a requirement is specified."""

    id: str
    title: str | None
    source_file: str | None
    source_doc: str | None


class IssueRef(BaseModel):
    id: str
    work_item_id: int | None
    project_url: str | None
    title: str | None
    kind: str | None = None
    state: str | None = None
    via: list[str]
    via_omitted: int = 0


class CommitRef(BaseModel):
    """A git commit or a TFVC changeset (`vcs`). Two sources reading clones of
    one repository list a commit twice, with the same `native_id` (SHA)."""

    id: str
    vcs: str | None
    native_id: str | None
    project_url: str | None
    repository: str | None = Field(default=None, description="A Git commit's repository.")
    author: str | None = None
    committed_at: str | None = None
    comment: str | None = Field(default=None, description="A Git commit's is shortened; get_node gives it in full.")
    via: list[str]
    via_omitted: int = 0


class FileRef(BaseModel):
    id: str
    code_root: str | None
    path: str | None
    changes: list[str] = Field(description="Change kinds seen across the links: add, edit, delete, rename.")
    via: list[str]
    via_omitted: int = 0


class RequirementRef(BaseModel):
    req_id: str
    specified_in: list[Spec]
    via: list[str]
    via_omitted: int = 0


class FindResult(BaseModel):
    query: str
    matches: list[NodeRef]


class TraceRequirementResult(BaseModel):
    req_id: str
    specified_in: list[Spec]
    issues: list[IssueRef] = Field(description="Issues whose text cites the requirement.")
    issues_omitted: int = 0
    commits: list[CommitRef] = Field(
        description="Commits and changesets that cite it (in the message or a merged branch's name), "
        "or reference an issue that does. The newest, up to `limit`."
    )
    commits_omitted: int = 0
    files: list[FileRef] = Field(description="Files those issues and commits changed.")
    files_omitted: int = 0
    attached_to: list[IssueRef] = Field(description="Issues that attach a document specifying it.")
    did_you_mean: list[str] = Field(
        default_factory=list,
        description="Known requirement IDs that differ only in punctuation, case or zero-padding; set when nothing matched.",
    )
    unresolved: list[Unresolved]
    unresolved_omitted: int = 0


class FileTrace(BaseModel):
    id: str
    code_root: str | None
    path: str | None
    match: Literal["exact", "suffix"]
    issues: list[IssueRef] = Field(description="Issues linked by any commit, listed or not.")
    issues_omitted: int = 0
    commits: list[CommitRef] = Field(description="Commits and changesets that changed the file: the newest, up to `limit`.")
    commits_omitted: int = 0
    requirements: list[RequirementRef] = Field(description="Cited by those issues or by any commit, listed or not.")
    requirements_omitted: int = 0
    unresolved: list[Unresolved]
    unresolved_omitted: int = 0


class TraceFileResult(BaseModel):
    path: str
    files: list[FileTrace] = Field(description="One entry per matching file; several when the path is ambiguous.")
    files_omitted: int = 0


class DocumentMatch(BaseModel):
    source_doc: str
    source_file: str | None
    match: Literal["md5", "filename"]


class Attachment(BaseModel):
    name: str
    md5: str = Field(description="Empty when the attachment was over the size cap.")
    is_diff: bool = Field(description="True when the attachment was parsed as a diff (it has CHANGES links).")
    documents: list[DocumentMatch]


class IssueDetail(BaseModel):
    id: str
    work_item_id: int | None
    project_url: str | None
    title: str | None
    kind: str | None
    state: str | None
    area_path: str | None
    iteration_path: str | None
    estimate: float | str | None
    description: str | None
    acceptance_criteria: str | None
    parent: IssueRef | None
    children: list[IssueRef]
    related: list[IssueRef]
    changesets: list[CommitRef] = Field(
        description="TFVC changesets linked to the work item, and Git commits that cite it as AB#<id>: the newest, up to `limit`."
    )
    changesets_omitted: int = 0
    files: list[FileRef]
    files_omitted: int = 0
    attachments: list[Attachment]
    requirements: list[RequirementRef]
    requirements_omitted: int = 0
    unresolved: list[Unresolved]
    unresolved_omitted: int = 0


class IssueHistoryResult(BaseModel):
    work_item_id: int
    matches: list[IssueDetail] = Field(description="One entry per project with this work item id.")


class Edge(BaseModel):
    direction: Literal["out", "in"]
    type: str
    other: NodeRef
    properties: dict[str, Any]


class NodeDetail(BaseModel):
    id: str
    type: str | None
    labels: list[str]
    properties: dict[str, Any]
    edges: list[Edge]


class GetNodeResult(BaseModel):
    node: NodeDetail | None


class ProjectCount(BaseModel):
    project_url: str
    issues: int
    commits: int


class CodeRootCount(BaseModel):
    code_root: str
    files: int


class RepositoryCount(BaseModel):
    name: str = Field(description="The source's first code root. Sources that share it count as one.")
    vcs: str | None
    commits: int


class OverviewResult(BaseModel):
    schema_version: str = Field(description="The kg-schema version this server reads.")
    graph_schema_versions: list[str] = Field(description="kg-schema versions the graph's nodes were written with.")
    counts: dict[str, int]
    projects: list[ProjectCount] = Field(description="Azure DevOps projects.")
    repositories: list[RepositoryCount] = Field(description="Git repositories.")
    code_roots: list[CodeRootCount]
