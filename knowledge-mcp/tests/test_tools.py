"""The six traceability tools against the seed graph (ADR-0038).

The seed is the synthetic sample project:
- work item 100 (Feature) is the parent of 101 (User Story);
- 101 cites BR01, BR02 and BR03 (BR03 is specified nowhere), attaches
  fix-101.diff and "Billing spec.docx", and is linked from changeset 2001;
- 102 (Bug) cites BR02, is related to 101, attaches rounding.PATCH and an
  oversized huge.diff, and is linked from changesets 2001 and 2002;
- changeset 2001 cites BR01 and changes Invoice.cs, TaxRule.cs, Legacy.cs;
- "Billing spec.docx" specifies BR01 and BR02.
"""

from __future__ import annotations

from typing import Any

import pytest
from mcp.shared.memory import create_connected_server_and_client_session

from knowledge_mcp.graph import GraphReader
from knowledge_mcp.server import build_server
from knowledge_mcp.settings import Settings

from .conftest import PROJECT, call, write

pytestmark = pytest.mark.neo4j

SPEC_MD5 = "d244c44f3c583b216e62b9b04be0f60f"  # work item 101's "Billing spec.docx" attachment


def by(items: list[dict[str, Any]], key: str) -> dict[Any, dict[str, Any]]:
    return {item[key]: item for item in items}


# ── the tool surface ────────────────────────────────────────────────────


async def test_six_read_only_tools_each_declare_an_output_schema(graph: GraphReader) -> None:
    async with create_connected_server_and_client_session(build_server(graph, Settings())) as client:
        tools = (await client.list_tools()).tools

    assert sorted(t.name for t in tools) == [
        "find",
        "get_node",
        "graph_overview",
        "issue_history",
        "trace_file",
        "trace_requirement",
    ]
    for tool in tools:
        assert tool.outputSchema is not None, tool.name
        assert tool.annotations is not None and tool.annotations.readOnlyHint, tool.name


# ── find ────────────────────────────────────────────────────────────────


async def test_find_matches_names_paths_and_ids_across_types(graph: GraphReader) -> None:
    result = await call(graph, "find", query="rounding")
    found = {(m["type"], m["name"]) for m in result["matches"]}
    assert ("ISSUE", "Rounding error on totals") in found
    assert ("SOURCE_FILE", "src/Billing/Rounding.cs") in found

    by_req = await call(graph, "find", query="br01")
    assert [(m["type"], m["req_id"]) for m in by_req["matches"]] == [("REQUIREMENT", "BR01")]

    by_id = await call(graph, "find", query="101", types=["ISSUE"])
    assert [m["work_item_id"] for m in by_id["matches"]] == [101]


async def test_find_rejects_a_type_outside_kg_schema(graph: GraphReader) -> None:
    async with create_connected_server_and_client_session(build_server(graph, Settings())) as client:
        result = await client.call_tool("find", {"query": "x", "types": ["NOT_A_TYPE"]})
    assert result.isError


async def test_find_accepts_the_rule_flow_and_decision_types(graph: GraphReader) -> None:
    # The sample project has no such nodes (yet); the filter must still know the types.
    result = await call(graph, "find", query="x", types=["RULE", "FLOW", "DECISION"])
    assert result["matches"] == []


async def test_find_rejects_an_empty_query_instead_of_listing_everything(graph: GraphReader) -> None:
    async with create_connected_server_and_client_session(build_server(graph, Settings())) as client:
        result = await client.call_tool("find", {"query": "   "})
    assert result.isError


# ── trace_requirement ───────────────────────────────────────────────────


async def test_trace_requirement_joins_specs_issues_commits_and_files(graph: GraphReader) -> None:
    result = await call(graph, "trace_requirement", req_id="BR01")

    assert [s["source_file"] for s in result["specified_in"]] == ["Billing spec.docx"]

    issues = by(result["issues"], "work_item_id")
    assert set(issues) == {101}
    assert issues[101]["via"] == ["requirement_ids of work item 101"]

    commits = by(result["commits"], "native_id")
    assert set(commits) == {"2001"}
    assert commits["2001"]["via"] == ["references work item 101", "requirement_ids of changeset 2001"]

    files = by(result["files"], "path")
    assert set(files) == {"src/Billing/Invoice.cs", "src/Billing/TaxRule.cs", "src/Billing/Legacy.cs"}
    # Both link sources are kept, each with its own provenance (ADR-0035).
    assert files["src/Billing/Invoice.cs"]["via"] == ["attachment fix-101.diff", "changeset 2001"]
    assert files["src/Billing/Legacy.cs"]["via"] == ["changeset 2001"]
    assert files["src/Billing/Legacy.cs"]["changes"] == ["delete"]

    attached = by(result["attached_to"], "work_item_id")
    assert attached[101]["via"] == ["attachment 'Billing spec.docx' (filename)"]
    assert result["unresolved"] == []


async def test_a_cited_requirement_with_no_spec_is_reported_unresolved(graph: GraphReader) -> None:
    result = await call(graph, "trace_requirement", req_id="BR03")

    assert result["specified_in"] == []
    assert [i["work_item_id"] for i in result["issues"]] == [101]
    assert result["unresolved"] == [
        {"kind": "requirement", "ref": "BR03", "via": ["requirement_ids of work item 101"], "via_omitted": 0}
    ]


async def test_an_unnormalised_requirement_id_gets_suggestions_not_a_loose_join(graph: GraphReader) -> None:
    result = await call(graph, "trace_requirement", req_id="br-1")

    assert result["specified_in"] == [] and result["issues"] == []
    assert result["did_you_mean"] == ["BR01"]


# ── trace_file ──────────────────────────────────────────────────────────


async def test_trace_file_reaches_issues_commits_and_requirements(graph: GraphReader) -> None:
    result = await call(graph, "trace_file", path="src/Billing/Invoice.cs")

    [trace] = result["files"]
    assert (trace["code_root"], trace["path"], trace["match"]) == ("billing", "src/Billing/Invoice.cs", "exact")

    issues = by(trace["issues"], "work_item_id")
    assert issues[101]["via"] == ["attachment fix-101.diff", "changeset 2001"]
    assert issues[102]["via"] == ["changeset 2001"]

    commits = by(trace["commits"], "native_id")
    assert set(commits) == {"2001"}
    assert commits["2001"]["via"] == ["changeset 2001"]

    requirements = by(trace["requirements"], "req_id")
    assert set(requirements) == {"BR01", "BR02"}
    assert requirements["BR01"]["via"] == ["requirement_ids of changeset 2001", "requirement_ids of work item 101"]
    assert requirements["BR02"]["via"] == ["requirement_ids of work item 101", "requirement_ids of work item 102"]
    assert [s["source_file"] for s in requirements["BR01"]["specified_in"]] == ["Billing spec.docx"]
    assert trace["unresolved"] == [
        {"kind": "requirement", "ref": "BR03", "via": ["requirement_ids of work item 101"], "via_omitted": 0}
    ]


async def test_trace_file_normalises_the_path_and_falls_back_to_a_suffix(graph: GraphReader) -> None:
    windows = await call(graph, "trace_file", path=".\\SRC\\billing\\invoice.cs")
    assert [(f["path"], f["match"]) for f in windows["files"]] == [("src/Billing/Invoice.cs", "exact")]

    suffix = await call(graph, "trace_file", path="Invoice.cs")
    assert [(f["path"], f["match"]) for f in suffix["files"]] == [("src/Billing/Invoice.cs", "suffix")]

    assert (await call(graph, "trace_file", path="Nope.cs"))["files"] == []
    assert (await call(graph, "trace_file", path="Invoice.cs", code_root="other"))["files"] == []


async def test_trace_file_returns_every_code_root_that_has_the_path(graph: GraphReader, neo4j_driver: Any) -> None:
    write(
        neo4j_driver,
        "CREATE (:SOURCE_FILE {id: 'other-invoice', name: 'src/Billing/Invoice.cs', "
        "code_root: 'other', path: 'src/Billing/Invoice.cs', origin: 'explicit'})",
    )

    result = await call(graph, "trace_file", path="src/Billing/Invoice.cs")
    assert sorted(f["code_root"] for f in result["files"]) == ["billing", "other"]


# ── issue_history ───────────────────────────────────────────────────────


async def test_issue_history_gathers_links_files_attachments_and_requirements(graph: GraphReader) -> None:
    result = await call(graph, "issue_history", work_item_id=101)

    [issue] = result["matches"]
    assert (issue["title"], issue["kind"], issue["project_url"]) == (
        "Invoice totals include tax",
        "User Story",
        PROJECT,
    )
    assert issue["parent"]["work_item_id"] == 100
    assert issue["parent"]["via"] == ["parent_id of work item 101"]
    assert issue["children"] == []
    related = by(issue["related"], "work_item_id")
    assert related[102]["via"] == ["related_ids of work item 102"]

    assert [(c["native_id"], c["via"]) for c in issue["changesets"]] == [("2001", ["changeset 2001"])]

    files = by(issue["files"], "path")
    assert files["src/Billing/Invoice.cs"]["via"] == ["attachment fix-101.diff", "changeset 2001"]
    assert files["src/Billing/Legacy.cs"]["via"] == ["changeset 2001"]

    attachments = by(issue["attachments"], "name")
    assert attachments["fix-101.diff"]["is_diff"] is True
    assert attachments["fix-101.diff"]["documents"] == []
    spec = attachments["Billing spec.docx"]
    assert spec["is_diff"] is False
    assert [(d["source_file"], d["match"]) for d in spec["documents"]] == [("Billing spec.docx", "filename")]

    requirements = by(issue["requirements"], "req_id")
    assert set(requirements) == {"BR01", "BR02"}
    assert issue["unresolved"] == [
        {"kind": "requirement", "ref": "BR03", "via": ["requirement_ids of work item 101"], "via_omitted": 0}
    ]


async def test_issue_history_lists_children_and_reports_unmatched_attachments(graph: GraphReader) -> None:
    [feature] = (await call(graph, "issue_history", work_item_id=100))["matches"]
    assert [(c["work_item_id"], c["via"]) for c in feature["children"]] == [(101, ["parent_id of work item 101"])]

    [bug] = (await call(graph, "issue_history", work_item_id=102))["matches"]
    assert [c["native_id"] for c in bug["changesets"]] == ["2001", "2002"]
    # The oversized diff wrote no CHANGES edges, so it's an attachment that
    # matched nothing; the parsed patch is a diff, not a missing document.
    assert {"kind": "attachment", "ref": "huge.diff", "via": ["attachments of work item 102"], "via_omitted": 0} in bug["unresolved"]
    assert not any(u["ref"] == "rounding.PATCH" for u in bug["unresolved"])


async def test_an_attachment_matches_a_document_by_md5_before_its_name(graph: GraphReader, neo4j_driver: Any) -> None:
    write(
        neo4j_driver,
        "CREATE (:REQUIREMENT {id: 'renamed', req_id: 'BR09', name: 'renamed', source_file: 'Renamed.docx', "
        "source_doc: 'doc-renamed', content_hash: $md5, origin: 'extracted'})",
        md5=SPEC_MD5,
    )

    [issue] = (await call(graph, "issue_history", work_item_id=101))["matches"]
    spec = by(issue["attachments"], "name")["Billing spec.docx"]
    assert [(d["source_file"], d["match"]) for d in spec["documents"]] == [("Renamed.docx", "md5")]


async def test_an_ambiguous_work_item_id_returns_every_project(graph: GraphReader, neo4j_driver: Any) -> None:
    write(
        neo4j_driver,
        "CREATE (:ISSUE {id: 'other-101', name: 'Elsewhere', work_item_id: 101, "
        "project_url: 'https://ado.example.test/DefaultCollection/Other', origin: 'explicit'})",
    )

    both = await call(graph, "issue_history", work_item_id=101)
    assert sorted(m["project_url"] for m in both["matches"]) == [
        "https://ado.example.test/DefaultCollection/Other",
        PROJECT,
    ]
    one = await call(graph, "issue_history", work_item_id=101, project_url=PROJECT)
    assert [m["title"] for m in one["matches"]] == ["Invoice totals include tax"]
    assert (await call(graph, "issue_history", work_item_id=999))["matches"] == []


async def test_issues_without_a_project_still_find_their_parent_and_related(
    graph: GraphReader, neo4j_driver: Any
) -> None:
    write(
        neo4j_driver,
        "CREATE (:ISSUE {id: 'np-1', name: 'Parent', work_item_id: 1, origin: 'explicit'}), "
        "(:ISSUE {id: 'np-2', name: 'Child', work_item_id: 2, parent_id: 1, related_ids: [3], origin: 'explicit'}), "
        "(:ISSUE {id: 'np-3', name: 'Sibling', work_item_id: 3, origin: 'explicit'})",
    )

    [child] = (await call(graph, "issue_history", work_item_id=2))["matches"]
    assert child["parent"]["work_item_id"] == 1
    assert [r["work_item_id"] for r in child["related"]] == [3]
    assert child["unresolved"] == []


# ── get_node and graph_overview ─────────────────────────────────────────


async def test_get_node_returns_properties_and_direct_edges(graph: GraphReader) -> None:
    [ref] = (await call(graph, "find", query="Invoice totals include tax"))["matches"]
    result = await call(graph, "get_node", id=ref["id"])

    node = result["node"]
    assert node["type"] == "ISSUE"
    assert node["properties"]["work_item_id"] == 101
    edges = {(e["direction"], e["type"], e["other"]["name"]) for e in node["edges"]}
    assert ("out", "CHANGES", "src/Billing/Invoice.cs") in edges
    assert ("in", "REFERENCES", "C2001") in edges

    assert (await call(graph, "get_node", id="no-such-node"))["node"] is None


async def test_graph_overview_counts_types_projects_and_code_roots(graph: GraphReader) -> None:
    result = await call(graph, "graph_overview")

    assert result["counts"]["ISSUE"] == 3
    assert result["counts"]["SOURCE_FILE"] == 4
    assert result["projects"] == [{"project_url": PROJECT, "issues": 3, "commits": 2}]
    assert result["code_roots"] == [{"code_root": "billing", "files": 4}]
    assert result["schema_version"]
    assert result["graph_schema_versions"] == [result["schema_version"]]
