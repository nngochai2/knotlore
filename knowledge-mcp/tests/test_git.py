"""The traceability tools over Git commits (ADR-0048, ADR-0038's amendment).

`git_seed_graph.json` is the synthetic billing repository as one source read
it, plus its three newest commits as a second source read them on a clone.
Its code root is the sample project's, so both change the same files.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from knowledge_mcp.graph import GraphReader

from .conftest import call, write

pytestmark = pytest.mark.neo4j

OTHER = "https://ado.example.test/DefaultCollection/Other"
AB123 = "AB#123: print totals"
OFFSETS = ["Correct the tax table", "Add the tax table"]


def subjects(commits: list[dict[str, Any]]) -> list[str]:
    """Git commits by subject, changesets by number."""
    return [c["comment"].split("\n")[0] if c["vcs"] == "git" else c["native_id"] for c in commits]


def commit(commits: list[dict[str, Any]], subject: str) -> dict[str, Any]:
    return next(c for c in commits if (c["comment"] or "").startswith(subject))


def sha(git_seed: dict[str, Any], subject: str) -> str:
    return next(
        n["properties"]["native_id"]
        for n in git_seed["nodes"]
        if str(n["properties"].get("comment", "")).startswith(subject)
    )


def merge(git_seed: dict[str, Any], branch: str) -> str:
    return f"merge {sha(git_seed, f'Merge branch {branch!r}')[:12]} ({branch})"


def by_ref(unresolved: list[dict[str, Any]]) -> dict[str, list[str]]:
    return {u["ref"]: u["via"] for u in unresolved}


async def trace(graph: GraphReader, path: str, **arguments: Any) -> dict[str, Any]:
    [found] = (await call(graph, "trace_file", path=path, **arguments))["files"]
    result: dict[str, Any] = found
    return result


def add_issue(driver: Any, node_id: str, work_item_id: int, project: str, **properties: Any) -> None:
    write(
        driver,
        "CREATE (:ISSUE {id: $id, name: $id, tracker: 'azure-devops', work_item_id: $wid, "
        "project_url: $project, origin: 'explicit'}) WITH 1 AS _ MATCH (i:ISSUE {id: $id}) SET i += $more",
        id=node_id,
        wid=work_item_id,
        project=project,
        more=properties,
    )


# ── trace_file ──────────────────────────────────────────────────────────


async def test_trace_file_lists_commits_issue_keys_and_requirements_with_via(
    git_graph: GraphReader, git_seed: dict[str, Any]
) -> None:
    result = await trace(git_graph, "src/Billing/Invoice.cs")

    # Changesets first, as before; then Git commits, newest first. The clone's
    # copy of a commit is listed too, under the same SHA.
    assert subjects(result["commits"]) == [
        "2001",
        AB123,
        AB123,
        "AB#101 show the tax rate",
        "ABC-1: tax rule for br 2",
        "Add the billing module (BR-1)",
    ]
    first, second = result["commits"][1:3]
    assert first["native_id"] == second["native_id"] == sha(git_seed, AB123)
    assert first["id"] != second["id"]
    assert (first["repository"], first["project_url"]) == ("billing", None)
    assert first["via"] == [f"commit {first['native_id'][:12]}"]
    assert result["commits_omitted"] == 0

    tax, rate = sha(git_seed, "ABC-1")[:12], sha(git_seed, "AB#101")[:12]
    issues = {i["work_item_id"]: i for i in result["issues"]}
    assert f"issue_keys of commit {rate}" in issues[101]["via"]
    keys = by_ref([u for u in result["unresolved"] if u["kind"] == "issue"])
    assert keys["ABC-1"] == [f"issue_keys of commit {tax}"]
    assert keys["AB#123"] == [f"issue_keys of commit {first['native_id'][:12]}"]

    requirements = {r["req_id"]: r["via"] for r in result["requirements"]}
    assert f"requirement_ids of commit {tax}" in requirements["BR02"]


async def test_a_key_from_a_branch_name_names_the_merge_and_the_branch(
    git_only: GraphReader, git_seed: dict[str, Any]
) -> None:
    result = await trace(git_only, "src/Billing/Rounding.cs")

    rounded, half_up = sha(git_seed, "Round totals")[:12], sha(git_seed, "ABC-3: round")[:12]
    keys = by_ref([u for u in result["unresolved"] if u["kind"] == "issue"])
    # A key only the branch names.
    assert keys["ABC-2"] == [
        f"branch_issue_keys of commit {rounded}: {merge(git_seed, 'feature/ABC-2-rounding')}"
    ]
    # One in both the message and the branch.
    branch = merge(git_seed, "feature/ABC-3-BR-2")
    assert keys["ABC-3"] == [f"branch_issue_keys of commit {half_up}: {branch}", f"issue_keys of commit {half_up}"]
    assert keys["#123"] == [f"issue_keys of commit {half_up}"]
    # A requirement only the branch names.
    cited = f"branch_requirement_ids of commit {half_up}: {branch}"
    assert [(u["ref"], u["via"]) for u in result["unresolved"] if u["kind"] == "requirement"] == [("BR02", [cited])]


async def test_ab_keys_list_every_project_and_a_plain_number_stays_unresolved(
    git_graph: GraphReader, neo4j_driver: Any
) -> None:
    for node_id, work_item_id, project in (("a-123", 123, "https://a.test/c/P"), ("b-123", 123, OTHER)):
        add_issue(neo4j_driver, node_id, work_item_id, project, requirement_ids=["BR09"])
    # Another tracker's 123 is not Azure DevOps work item 123.
    write(neo4j_driver, "CREATE (:ISSUE {id: 'gh-123', tracker: 'github', work_item_id: 123, origin: 'explicit'})")

    invoice = await trace(git_graph, "src/Billing/Invoice.cs")
    listed = [i["id"] for i in invoice["issues"] if i["work_item_id"] == 123]
    assert listed == ["a-123", "b-123"]
    assert not any(u["ref"] == "AB#123" for u in invoice["unresolved"])
    assert "BR09" in [u["ref"] for u in invoice["unresolved"]]  # their requirements are followed

    rounding = await trace(git_graph, "src/Billing/Rounding.cs")
    assert "#123" in by_ref(rounding["unresolved"])
    assert not {i["work_item_id"] for i in rounding["issues"]} & {123}


async def test_git_commits_are_ordered_by_time_not_by_the_text_of_their_date(git_only: GraphReader) -> None:
    result = await trace(git_only, "src/Billing/Tax.cs")

    later, earlier = OFFSETS
    assert subjects(result["commits"]) == [later, later, earlier, earlier, "OPS-7 rename the tax rule"]
    newest, older = result["commits"][0], result["commits"][2]
    assert newest["committed_at"] < older["committed_at"]  # as text, the other way round


# ── trace_requirement ───────────────────────────────────────────────────


async def test_trace_requirement_finds_commits_by_message_branch_and_work_item(
    git_graph: GraphReader, git_seed: dict[str, Any]
) -> None:
    result = await call(graph=git_graph, tool="trace_requirement", req_id="BR02")

    commits = result["commits"]
    half_up = sha(git_seed, "ABC-3: round")[:12]
    assert commit(commits, "ABC-3: round")["via"] == [
        f"branch_requirement_ids of commit {half_up}: {merge(git_seed, 'feature/ABC-3-BR-2')}"
    ]
    tax = sha(git_seed, "ABC-1")[:12]
    assert commit(commits, "ABC-1")["via"] == [f"requirement_ids of commit {tax}"]
    # Work item 101 cites BR02, so a commit that cites AB#101 counts.
    rate = commit(commits, "AB#101")
    assert rate["via"] == [f"issue_keys of commit {rate['native_id'][:12]}", "references work item 101"]
    # Work item 102 does too, and only a branch name cites it.
    credit = commit(commits, "Fix the rounding of credit")
    assert credit["via"] == [
        f"branch_issue_keys of commit {credit['native_id'][:12]}: {merge(git_seed, 'bugfix/AB#102-rounding')}",
        "references work item 102",
    ]
    files = {f["path"] for f in result["files"]}
    assert {"src/Billing/Rounding.cs", "src/Billing/CreditNote.cs", "src/Billing/TaxRule.cs"} <= files
    assert {"ABC-1", "ABC-3", "#123"} <= {u["ref"] for u in result["unresolved"] if u["kind"] == "issue"}


async def test_a_requirement_only_commits_cite_with_no_spec_is_unresolved(git_only: GraphReader) -> None:
    result = await call(git_only, "trace_requirement", req_id="BR02")

    [missing] = [u for u in result["unresolved"] if u["kind"] == "requirement"]
    assert [v.split()[0] for v in missing["via"]] == [
        "branch_requirement_ids",
        "requirement_ids",
        "requirement_ids",
    ]


# ── issue_history ───────────────────────────────────────────────────────


async def test_issue_history_includes_git_commits_that_cite_the_work_item(
    git_graph: GraphReader, git_seed: dict[str, Any]
) -> None:
    [issue] = (await call(git_graph, "issue_history", work_item_id=101))["matches"]
    assert subjects(issue["changesets"]) == ["2001", "AB#101 show the tax rate"]
    assert issue["changesets"][1]["via"] == [f"issue_keys of commit {sha(git_seed, 'AB#101')[:12]}"]
    invoice = next(f for f in issue["files"] if f["path"] == "src/Billing/Invoice.cs")
    assert f"commit {sha(git_seed, 'AB#101')[:12]}" in invoice["via"]

    [bug] = (await call(git_graph, "issue_history", work_item_id=102))["matches"]
    # The merge's own message cites it too.
    assert subjects(bug["changesets"]) == [
        "2001",
        "2002",
        "Merge branch 'bugfix/AB#102-rounding'",
        "Fix the rounding of credit notes",
    ]
    assert "src/Billing/CreditNote.cs" in [f["path"] for f in bug["files"]]


# ── bounded answers ─────────────────────────────────────────────────────


async def test_links_come_from_every_commit_not_only_the_listed_ones(
    git_only: GraphReader, git_seed: dict[str, Any]
) -> None:
    # Only the file's oldest commit cites BR01.
    result = await trace(git_only, "src/Billing/Invoice.cs", limit=2)

    assert subjects(result["commits"]) == [AB123, AB123]
    assert result["commits_omitted"] == 3
    module = sha(git_seed, "Add the billing module")[:12]
    [br01] = [u for u in result["unresolved"] if u["ref"] == "BR01"]
    assert br01["via"] == [f"requirement_ids of commit {module}"]
    # Four unresolved: BR01, BR02 and, newest first, AB#123 and AB#101, so ABC-1 is left out.
    assert [u["ref"] for u in result["unresolved"]] == ["BR01", "BR02"]
    assert result["unresolved_omitted"] == 3


async def test_via_lists_files_and_changesets_are_bounded_with_counts(git_graph: GraphReader) -> None:
    result = await call(git_graph, "trace_requirement", req_id="BR02", limit=1)
    assert len(result["commits"]) == len(result["files"]) == len(result["issues"]) == 1
    assert result["commits_omitted"] > 0 and result["files_omitted"] > 0 and result["issues_omitted"] == 1
    assert len(result["files"][0]["via"]) == 1

    [whole] = (await call(git_graph, "issue_history", work_item_id=102))["matches"]
    [bug] = (await call(git_graph, "issue_history", work_item_id=102, limit=2))["matches"]
    assert len(bug["changesets"]) == 2 and bug["changesets_omitted"] == 2
    assert bug["files_omitted"] == len(whole["files"]) - 2 > 0


async def test_a_file_with_2000_commits_gives_a_bounded_answer(git_graph: GraphReader, neo4j_driver: Any) -> None:
    # Copies of a real commit, each with its own key and a message at the size cap.
    write(
        neo4j_driver,
        "MATCH (c:COMMIT)-[r:CHANGES]->(f:SOURCE_FILE {path: 'src/Billing/Invoice.cs'}) "
        "WHERE c.comment STARTS WITH 'AB#101' "
        "UNWIND range(1, 2000) AS n "
        "CREATE (copy:COMMIT)-[s:CHANGES]->(f) SET copy = properties(c), s = properties(r), "
        "copy.id = 'copy-' + n, copy.native_id = right('000000000000' + n, 12) + c.native_id, copy.issue_keys = ['ABC-' + n, 'AB#101'], "
        "copy.requirement_ids = ['BR01'], copy.comment = $comment",
        comment="A long message. " * 600,
    )

    result = await trace(git_graph, "src/Billing/Invoice.cs")

    assert len(result["commits"]) == 50 and result["commits_omitted"] == 2006 - 50
    assert len(result["unresolved"]) == 50 and result["unresolved_omitted"] > 1900
    br01 = next(r for r in result["requirements"] if r["req_id"] == "BR01")
    assert len(br01["via"]) == 5 and br01["via_omitted"] > 1900
    copy = commit(result["commits"], "A long message.")
    assert len(copy["comment"]) <= 200 and copy["comment"].endswith("…")
    assert len(json.dumps(result)) < 60_000

    node = (await call(git_graph, "get_node", id=copy["id"]))["node"]
    assert len(node["properties"]["comment"]) == 9600


# ── find and graph_overview ─────────────────────────────────────────────


async def test_find_matches_any_longer_part_of_a_sha(git_only: GraphReader, git_seed: dict[str, Any]) -> None:
    full = sha(git_seed, AB123)
    for query in (full, full[:12], full[:20], full[5:30].upper()):
        matches = (await call(git_only, "find", query=query))["matches"]
        assert [(m["native_id"], m["repository"]) for m in matches] == [(full, "billing")] * 2, query
    assert (await call(git_only, "find", query=full[5:17]))["matches"] == []  # 12 from the middle


async def test_graph_overview_lists_git_repositories(git_graph: GraphReader) -> None:
    result = await call(git_graph, "graph_overview")

    # 16 commits and the clone's 3: two sources of one code root name count as one.
    assert result["repositories"] == [{"name": "billing", "vcs": "git", "commits": 19}]
    assert [(p["issues"], p["commits"]) for p in result["projects"]] == [(3, 2)]
    assert result["counts"]["COMMIT"] == 21


async def test_an_azure_devops_graph_has_no_repositories(graph: GraphReader) -> None:
    assert (await call(graph, "graph_overview"))["repositories"] == []
