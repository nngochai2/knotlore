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
from .traceability import Traceability

INSTRUCTIONS = (
    "Knotlore's knowledge graph: requirements from spec documents, work items, "
    "changesets/commits and the source files they changed, linked by traceability. "
    "Start with find() when you only have a keyword. Use trace_requirement() for "
    "'where is requirement X specified and what changed for it', trace_file() for "
    "'which work items and requirements touch this file', and issue_history() for "
    "one work item's links, changesets, files, attachments and requirements. "
    "Every link carries `via`, its provenance; `unresolved` lists links the source "
    "names but the graph can't follow. get_node() drills into any node by id; "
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
        and file path, or an exact work item / changeset id. `types` limits the
        search to kg-schema entity types such as REQUIREMENT, ISSUE, COMMIT,
        SOURCE_FILE. Exact matches come first."""
        return await to_thread.run_sync(trace.find, query, types, limit)

    @mcp.tool(annotations=_READ_ONLY)
    async def trace_requirement(req_id: str) -> TraceRequirementResult:
        """Where requirement `req_id` (normalised, e.g. BR01) is specified, the
        work items and commits that cite it, the files they changed, and the work
        items that attach a document specifying it. If nothing matches,
        `did_you_mean` suggests known IDs."""
        return await to_thread.run_sync(trace.trace_requirement, req_id)

    @mcp.tool(annotations=_READ_ONLY)
    async def trace_file(path: str, code_root: str | None = None) -> TraceFileResult:
        """Which work items and commits changed a source file, and which
        requirements they cite. `path` is repo-relative (case-insensitive); with
        no exact match it falls back to a suffix match. Several code roots can
        hold the same path: every match is returned unless `code_root` is given."""
        return await to_thread.run_sync(trace.trace_file, path, code_root)

    @mcp.tool(annotations=_READ_ONLY)
    async def issue_history(work_item_id: int, project_url: str | None = None) -> IssueHistoryResult:
        """One work item's fields, parent, children and related items,
        changesets, every file changed (by changeset and by attached diff),
        attachments matched to ingested documents, and requirements. Returns one
        match per project unless `project_url` is given."""
        return await to_thread.run_sync(trace.issue_history, work_item_id, project_url)

    @mcp.tool(annotations=_READ_ONLY)
    async def get_node(id: str) -> GetNodeResult:
        """One node by id, with all its properties and direct edges."""
        return await to_thread.run_sync(trace.get_node, id)

    @mcp.tool(annotations=_READ_ONLY)
    async def graph_overview() -> OverviewResult:
        """Counts per entity type, the kg-schema version, and the projects and
        code roots in the graph."""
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
