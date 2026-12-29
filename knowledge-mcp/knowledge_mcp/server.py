"""The FastMCP server: six read-only traceability tools on Streamable HTTP
at `/mcp`, and `GET /health` (ADR-0031, ADR-0038)."""

from __future__ import annotations

from anyio import to_thread
from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from .graph import GraphReader
from .kg import kg_schema
from .models import (
    FindResult,
    GetNodeResult,
    IssueHistoryResult,
    OverviewResult,
    TraceFileResult,
    TraceRequirementResult,
)
from .settings import Settings
from .traceability import DEFAULT_LIMIT, Traceability

INSTRUCTIONS = (
    "Knotlore's knowledge graph: requirements from spec documents, work items, "
    "TFVC changesets and Git commits, and the source files they changed, linked by traceability. "
    "Start with find() when you only have a keyword. Use trace_requirement() for "
    "'where is requirement X specified and what changed for it', trace_file() for "
    "'which commits, work items and requirements touch this file', and issue_history() for "
    "one Azure DevOps work item's links, changesets and commits, files, attachments and requirements. "
    "Every link carries `via`, its provenance; `unresolved` lists links the source "
    "names but the graph can't follow, such as a commit's issue key with no ingested issue. "
    "Long lists are cut to the newest entries, with `*_omitted` counts; raise `limit` for more. "
    "get_node() drills into any node by id; "
    "graph_overview() shows what's in the graph."
)

_READ_ONLY = ToolAnnotations(readOnlyHint=True, idempotentHint=True, openWorldHint=False)


def build_server(graph: GraphReader, settings: Settings) -> FastMCP:
    trace = Traceability(graph)
    mcp = FastMCP(
        "Knotlore knowledge",
        instructions=INSTRUCTIONS,
        host=settings.bind,
        port=settings.port,
        stateless_http=True,
        json_response=True,
    )

    @mcp.tool(annotations=_READ_ONLY)
    async def find(query: str, types: list[str] | None = None, limit: int = 20) -> FindResult:
        """Find nodes by keyword: a case-insensitive match on name, requirement ID
        and file path, an exact work item / changeset id, or a Git commit's SHA
        (in full, its first characters, or 13 or more from anywhere in it). `types` limits the
        search to kg-schema entity types such as REQUIREMENT, ISSUE, COMMIT,
        SOURCE_FILE. Exact matches come first."""
        return await to_thread.run_sync(trace.find, query, types, limit)

    @mcp.tool(annotations=_READ_ONLY)
    async def trace_requirement(req_id: str, limit: int = DEFAULT_LIMIT) -> TraceRequirementResult:
        """Where requirement `req_id` (normalised, e.g. BR01) is specified, the
        work items, changesets and Git commits that cite it, the files they
        changed, and the work items that attach a document specifying it. Lists
        the newest `limit` commits and says how many were left out. If nothing
        matches, `did_you_mean` suggests known IDs."""
        return await to_thread.run_sync(trace.trace_requirement, req_id, limit)

    @mcp.tool(annotations=_READ_ONLY)
    async def trace_file(path: str, code_root: str | None = None, limit: int = DEFAULT_LIMIT) -> TraceFileResult:
        """Which changesets, Git commits and work items changed a source file,
        the issues they link to and the requirements they cite. Lists the newest
        `limit` commits and says how many were left out; issues, requirements and
        unresolved keys come from all of them. `path` is repo-relative (case-insensitive); with
        no exact match it falls back to a suffix match. Several code roots can
        hold the same path: every match is returned unless `code_root` is given."""
        return await to_thread.run_sync(trace.trace_file, path, code_root, limit)

    @mcp.tool(annotations=_READ_ONLY)
    async def issue_history(
        work_item_id: int, project_url: str | None = None, limit: int = DEFAULT_LIMIT
    ) -> IssueHistoryResult:
        """One Azure DevOps work item's fields, parent, children and related
        items, `changesets` (TFVC changesets linked to it and Git commits that
        cite it as AB#<id>, the newest `limit`), every file changed (by those and
        by attached diffs), attachments matched to ingested documents, and
        requirements. Returns one match per project unless `project_url` is
        given."""
        return await to_thread.run_sync(trace.issue_history, work_item_id, project_url, limit)

    @mcp.tool(annotations=_READ_ONLY)
    async def get_node(id: str) -> GetNodeResult:
        """One node by id, with all its properties and direct edges."""
        return await to_thread.run_sync(trace.get_node, id)

    @mcp.tool(annotations=_READ_ONLY)
    async def graph_overview() -> OverviewResult:
        """Counts per entity type, the kg-schema version, and the Azure DevOps
        projects, Git repositories and code roots in the graph."""
        return await to_thread.run_sync(trace.overview)

    @mcp.custom_route("/health", methods=["GET"])  # type: ignore[untyped-decorator]  # the SDK leaves it untyped
    async def health(request: Request) -> Response:
        version = kg_schema().SCHEMA_VERSION
        try:
            await to_thread.run_sync(graph.ping)
        except Exception:
            return JSONResponse({"status": "degraded", "neo4j": "unreachable", "schema_version": version}, status_code=503)
        return JSONResponse({"status": "ok", "neo4j": "ok", "schema_version": version})

    return mcp
