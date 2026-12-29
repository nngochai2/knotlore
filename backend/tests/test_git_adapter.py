"""The Git history source (#30, ADR-0048): real repositories, real `git`, the
real `Pipeline.run`."""

from __future__ import annotations

import dataclasses
import json
import os
import stat
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from app.jobs.store import HashStore, InstanceStore, SourceKeyStore, connect, now_iso
from app.pipeline.core import Pipeline
from app.pipeline.sinks.dryrun import DryRunSink
from app.pipeline.sources.azure_devops.adapter import AzureDevOpsSourceAdapter
from app.pipeline.sources.azure_devops.config import load_azure_devops_config
from app.pipeline.sources.base import SourceNotFoundError, SourceUnavailableError
from app.pipeline.sources.git import matching, repository as repository_module
from app.pipeline.sources.git.adapter import GitSourceAdapter
from app.pipeline.sources.git.branches import merged_branch
from app.pipeline.sources.git.config import GitConfig, git_config_from_dict
from app.pipeline.sources.git.matching import find_references, without_pull_request_numbers
from app.pipeline.sources.git.text import clean_line, clean_message
from app.pipeline.types import Entity, ExtractionResult, JobResult
from fixtures.git_repo import GitRepo, billing_repository, shallow_clone
from test_ado_pipeline import OwnershipGraph

FIXTURES = Path(__file__).resolve().parent / "fixtures"

CONFIG: dict[str, Any] = {
    "name": "Billing repository",
    "code_roots": [{"name": "billing", "prefixes": ["src"]}],
    "issue_keys": [{"pattern": r"\b(?:ABC|OPS)-\d+\b", "flags": "IGNORECASE"}, {"pattern": r"\bAB#\d+\b"}],
    "requirement_id": {"pattern": r"\bBR[-\s]?(\d+)\b", "flags": "IGNORECASE", "format": "BR{:02d}"},
}


def _config(**settings: Any) -> GitConfig:
    return git_config_from_dict({**CONFIG, **settings})


def _run(
    folder: Path,
    graph: Any = None,
    store: HashStore | None = None,
    *,
    keys: SourceKeyStore | None = None,
    allow_empty: bool = False,
    **settings: Any,
) -> JobResult:
    config = _config(**settings)
    return Pipeline().run(
        GitSourceAdapter(config),
        str(folder),
        [graph or DryRunSink()],
        config,
        lambda doc_id, fraction: None,
        store=store,
        instance_id="git" if store is not None else None,
        keys=keys,
        allow_empty_source=allow_empty,
    )


def _read(folder: Path, **settings: Any) -> tuple[JobResult, dict[str, ExtractionResult]]:
    """The results by commit SHA."""
    sink = DryRunSink()
    result = _run(folder, sink, **settings)
    assert not [s for s in result.doc_statuses if s.outcome == "failed"], result.doc_statuses
    return result, {_commit(r).properties["native_id"]: r for r in sink.results.values()}


def _commit(result: ExtractionResult) -> Entity:
    [commit] = [e for e in result.entities if e.type == "COMMIT"]
    return commit


def _properties(result: ExtractionResult) -> dict[str, Any]:
    return _commit(result).properties


def _changes(result: ExtractionResult) -> dict[str, str]:
    """path -> change, of the files under the code roots."""
    names = {e.id: e.name for e in result.entities}
    return {names[r.to_id]: str(r.properties["change"]) for r in result.relationships}


def _graph() -> tuple[OwnershipGraph, HashStore]:
    return OwnershipGraph(), HashStore(connect(":memory:"))


def _outcomes(result: JobResult) -> dict[str, int]:
    counts: dict[str, int] = {}
    for status in result.doc_statuses:
        counts[status.outcome] = counts.get(status.outcome, 0) + 1
    return counts


@pytest.fixture(scope="module")
def billing(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, dict[str, str]]:
    """Read only."""
    repo, shas = billing_repository(tmp_path_factory.mktemp("git") / "billing")
    return repo.folder, shas


# --- what a commit becomes ---------------------------------------------------


def test_the_fixtures_shas_are_stable(billing: tuple[Path, dict[str, str]]) -> None:
    assert billing[1]["non_ascii"] == "04df3174d7926b3bd6f6529caeda293d6d3a5a6c"


def test_each_commit_is_a_document_with_its_files(billing: tuple[Path, dict[str, str]]) -> None:
    folder, shas = billing
    result, commits = _read(folder)

    assert set(commits) == set(shas.values())
    assert result.warnings == []
    assert _changes(commits[shas["module"]]) == {"Billing/Invoice.cs": "add", "Billing/Legacy.cs": "add"}
    assert _changes(commits[shas["tax"]]) == {"Billing/TaxRule.cs": "add", "Billing/Invoice.cs": "edit"}
    assert _changes(commits[shas["rename"]]) == {"Billing/Tax.cs": "rename"}
    assert _changes(commits[shas["delete"]]) == {"Billing/Legacy.cs": "delete"}
    assert _changes(commits[shas["non_ascii"]]) == {"Billing/Überweisung.cs": "add"}
    assert _changes(commits[shas["no_key"]]) == {}  # outside every code root
    assert _changes(commits[shas["merge"]]) == {}


def test_a_commit_carries_its_metadata_and_no_email_address(billing: tuple[Path, dict[str, str]]) -> None:
    folder, shas = billing
    _, commits = _read(folder)
    tax = commits[shas["tax"]]

    assert _commit(tax).name == f"{shas['tax'][:12]} ABC-1: tax rule for br 2"
    assert _properties(tax) == {
        "vcs": "git",
        "native_id": shas["tax"],
        "repository": "billing",
        "author": "Dev One",
        "committed_at": "2023-11-15T00:13:20+00:00",
        "comment": "ABC-1: tax rule for br 2\n\nCo-authored-by: Dev Two <[email]>",
        "issue_keys": ["ABC-1"],
        "requirement_ids": ["BR02"],
        "branch_issue_keys": [],
        "branch_issue_key_vias": [],
        "branch_requirement_ids": [],
        "branch_requirement_id_vias": [],
    }
    [renamed] = commits[shas["rename"]].relationships
    assert renamed.properties == {
        "via": f"commit {shas['rename'][:12]}",
        "change": "rename",
        "raw_path": "src/Billing/Tax.cs",
        "renamed_from": "src/Billing/TaxRule.cs",
    }
    everything = json.dumps([dataclasses.asdict(r) for r in commits.values()])
    assert "example.test" not in everything


def test_keys_come_from_the_message_and_from_the_merged_branch(billing: tuple[Path, dict[str, str]]) -> None:
    folder, shas = billing
    _, commits = _read(folder)

    rounding = _properties(commits[shas["rounding"]])
    assert rounding["issue_keys"] == []
    assert rounding["branch_issue_keys"] == ["ABC-2"]
    assert rounding["branch_issue_key_vias"] == [f"merge {shas['merge'][:12]} (feature/ABC-2-rounding)"]
    # The merge matches its own message in full.
    assert _properties(commits[shas["merge"]])["issue_keys"] == ["ABC-2"]
    assert _properties(commits[shas["merge"]])["branch_issue_keys"] == []
    assert _properties(commits[shas["no_key"]])["branch_issue_keys"] == []
    assert _properties(commits[shas["non_ascii"]])["issue_keys"] == ["AB#42"]
    assert _properties(commits[shas["module"]])["requirement_ids"] == ["BR01"]


def test_branch_names_can_be_turned_off(billing: tuple[Path, dict[str, str]]) -> None:
    folder, shas = billing
    _, commits = _read(folder, branch_names=False)

    assert _properties(commits[shas["rounding"]])["branch_issue_keys"] == []


def test_the_newest_commit_is_read_first(billing: tuple[Path, dict[str, str]]) -> None:
    folder, shas = billing
    result, _ = _read(folder)

    assert [s.label.split()[0] for s in result.doc_statuses if s.label] == [
        shas[name][:12]
        for name in ("non_ascii", "delete", "rename", "merge", "no_key", "rounding", "tax", "module")
    ]


def test_a_bare_repository_is_read_the_same(billing: tuple[Path, dict[str, str]], tmp_path: Path) -> None:
    GitRepo(tmp_path / "runner").git("clone", "--quiet", "--bare", billing[0].as_uri(), str(tmp_path / "bare"))

    assert set(_read(tmp_path / "bare")[1]) == set(billing[1].values())


# --- one file, one node ------------------------------------------------------


def test_a_file_a_git_commit_and_a_tfvc_changeset_change_is_one_node(
    billing: tuple[Path, dict[str, str]],
) -> None:
    ado_config = load_azure_devops_config(str(FIXTURES / "azure_devops_config.yml"))
    ado = DryRunSink()
    Pipeline().run(
        AzureDevOpsSourceAdapter(ado_config),
        f"fixture:{FIXTURES / 'azure_devops'}",
        [ado],
        ado_config,
        lambda doc_id, fraction: None,
    )
    _, commits = _read(billing[0])

    def files(results: Any) -> dict[str, str]:
        return {e.name: e.id for r in results for e in r.entities if e.type == "SOURCE_FILE"}

    tfvc, git = files(ado.results.values()), files(commits.values())
    # $/Sample/Main/src/... there is src/... here, so the path below the prefix
    # is `src/Billing/...` there and must be here too.
    _, whole = _read(billing[0], code_roots=[{"name": "billing"}])
    git = files(whole.values())
    assert git["src/Billing/Invoice.cs"] == tfvc["src/Billing/Invoice.cs"]


def test_paths_under_prefixes_and_across_their_edges(tmp_path: Path) -> None:
    repo = GitRepo(tmp_path / "repo")
    body = "".join(f"line {n}\n" for n in range(30))
    repo.commit("start", {"app/a.cs": body, "apple/b.cs": "b", "app/sub/c.cs": "c", "other/d.cs": body + "d\n"})
    repo.git("mv", "app/a.cs", "other/a.cs")
    out = repo.commit("out")
    repo.git("mv", "other/d.cs", "app/d.cs")
    into = repo.commit("into")

    _, commits = _read(
        repo.folder,
        code_roots=[{"name": "app", "prefixes": ["/app/"]}, {"name": "sub", "prefixes": ["app/sub"]}],
    )

    by_message = {_properties(c)["comment"]: c for c in commits.values()}
    roots = {e.name: e.properties["code_root"] for e in by_message["start"].entities if e.type == "SOURCE_FILE"}
    assert roots == {"a.cs": "app", "c.cs": "sub"}  # not apple/, and the longest prefix wins
    assert _changes(commits[out]) == {"a.cs": "delete"}
    assert _changes(commits[into]) == {"d.cs": "add"}


def test_paths_that_differ_only_by_case_are_one_edge(tmp_path: Path) -> None:
    repo = GitRepo(tmp_path / "repo")
    # Through the index, so it works where the file system ignores case.
    blob = repo.git("hash-object", "-w", "--stdin", stdin=b"x")
    repo.git("update-index", "--add", "--cacheinfo", f"100644,{blob},src/Foo.cs")
    repo.git("update-index", "--add", "--cacheinfo", f"100644,{blob},src/foo.cs")
    repo.git("commit", "--quiet", "-m", "both")

    _, commits = _read(repo.folder)

    [result] = commits.values()
    assert len(result.relationships) == 1


def test_a_path_that_is_not_utf8_keeps_its_bytes_and_a_submodule_is_skipped(tmp_path: Path) -> None:
    repo = GitRepo(tmp_path / "repo")
    stream = (
        b"blob\nmark :1\ndata 1\nx\n"
        b"commit refs/heads/main\ncommitter A <a@b> 1700000000 +0000\ndata 3\nraw\n"
        b"M 100644 :1 src/caf\xe9.cs\n"
        b"M 100644 :1 src/back\\slash.cs\n"
        b"M 160000 1111111111111111111111111111111111111111 src/vendor\n\n"
    )
    repo.git("fast-import", "--quiet", stdin=stream)

    _, commits = _read(repo.folder)

    [result] = commits.values()
    assert sorted(_changes(result)) == ["back\\slash.cs", "caf\\xe9.cs"]


# --- how much history --------------------------------------------------------


def test_since_reads_past_a_skewed_clock(tmp_path: Path) -> None:
    repo = GitRepo(tmp_path / "repo")
    new = repo.commit("newer, behind an older one", at=1000)
    repo.commit("clock was wrong", at=-1000)
    tip = repo.commit("tip", at=1001)

    _, commits = _read(repo.folder, since="2023-11-20")

    assert set(commits) == {new, tip}


def test_the_newest_commits_are_kept_and_the_run_says_so(billing: tuple[Path, dict[str, str]]) -> None:
    folder, shas = billing
    result, commits = _read(folder, max_commits=3)

    assert set(commits) == {shas["non_ascii"], shas["delete"], shas["rename"]}
    assert result.warnings == [
        "Only the newest 3 commits were read (max_commits); 5 older ones are left out."
    ]
    assert _read(folder, max_commits=8)[0].warnings == []


def test_branch_keys_come_from_merges_outside_the_range(billing: tuple[Path, dict[str, str]]) -> None:
    folder, shas = billing
    # Only the branch's commit: `ref` names it, the merge is outside `ref`.
    _, on_branch = _read(folder, ref="feature/ABC-2-rounding")
    assert _properties(on_branch[shas["rounding"]])["branch_issue_keys"] == []

    repo_range = _read(folder, max_commits=6)[1]
    assert _properties(repo_range[shas["rounding"]])["branch_issue_keys"] == ["ABC-2"]


def test_a_commit_over_the_file_limit_links_nothing_and_says_so(billing: tuple[Path, dict[str, str]]) -> None:
    folder, shas = billing
    result, commits = _read(folder, max_files_per_commit=2)

    assert commits[shas["module"]].relationships == ()
    assert commits[shas["module"]].document_warning == (
        "Changes 3 files, more than max_files_per_commit (2), so none are linked."
    )
    assert len(commits[shas["tax"]].relationships) == 2
    assert [s.warning is not None for s in result.doc_statuses].count(True) == 1


def test_a_shallow_clones_oldest_commits_link_nothing_until_unshallowed(tmp_path: Path) -> None:
    source, shas = billing_repository(tmp_path / "source")
    clone = tmp_path / "shallow"
    shallow_clone(source.folder, clone, 4)
    graph, store = _graph()

    first = _run(clone, graph, store)
    sink = DryRunSink()
    _run(clone, sink)

    [warning] = first.warnings
    assert "shallow" in warning and "git fetch --unshallow" in warning
    boundary = (clone / ".git" / "shallow").read_text().split()
    by_sha = {_properties(r)["native_id"]: r for r in sink.results.values()}
    assert boundary and all(by_sha[sha].relationships == () for sha in boundary)
    assert all(_properties(r)["branch_issue_keys"] == [] for r in by_sha.values())

    GitRepo(tmp_path / "runner").git(
        "--git-dir", str(clone / ".git"), "fetch", "--quiet", "--unshallow"
    )
    second = _run(clone, graph, store)

    assert second.warnings == []
    read_again = {s.label.split()[0] for s in second.doc_statuses if s.outcome == "updated" and s.label}
    # What gained parents, and what gained a branch key.
    assert {sha[:12] for sha in boundary} | {shas["rounding"][:12]} <= read_again
    assert any(s.outcome == "skipped" for s in second.doc_statuses)
    assert _run(clone, graph, store).doc_statuses[0].outcome == "skipped"


# --- what a later run does ---------------------------------------------------


def test_an_unchanged_repository_is_not_written_again(billing: tuple[Path, dict[str, str]]) -> None:
    graph, store = _graph()
    _run(billing[0], graph, store)
    writes = graph.writes

    second = _run(billing[0], graph, store)

    assert _outcomes(second) == {"skipped": 8}
    assert graph.writes == writes


def test_changing_the_range_reads_nothing_again_and_changing_a_pattern_reads_everything(
    billing: tuple[Path, dict[str, str]],
) -> None:
    folder, _ = billing
    graph, store = _graph()
    _run(folder, graph, store)

    assert _outcomes(_run(folder, graph, store, max_commits=5)) == {"skipped": 5, "removed": 3}
    assert _outcomes(_run(folder, graph, store)) == {"skipped": 5, "updated": 3}
    assert _outcomes(_run(folder, graph, store, since="2023-01-01")) == {"skipped": 8}
    assert _outcomes(_run(folder, graph, store, ref="main")) == {"skipped": 8}
    changed = [{"pattern": r"\bOPS-\d+\b"}]
    assert _outcomes(_run(folder, graph, store, issue_keys=changed)) == {"updated": 8}


def test_the_settings_left_out_of_the_fingerprint_are_real_ones() -> None:
    fields = {f.name for f in dataclasses.fields(GitConfig)}

    assert GitSourceAdapter.unfingerprinted_settings == {"ref", "since", "max_commits"}
    assert GitSourceAdapter.unfingerprinted_settings <= fields


def test_rewriting_history_removes_the_commits_that_are_gone(tmp_path: Path) -> None:
    repo = GitRepo(tmp_path / "repo")
    repo.commit("ABC-1 one", {"src/a.cs": "a"})
    old = repo.commit("ABC-2 two", {"src/b.cs": "b"})
    graph, store = _graph()
    _run(repo.folder, graph, store)

    repo.git("commit", "--quiet", "--amend", "-m", "ABC-2 two, reworded")
    result = _run(repo.folder, graph, store)

    assert _outcomes(result) == {"removed": 1, "updated": 1, "skipped": 1}
    assert old not in {p["native_id"] for p in graph.of_type("COMMIT").values()}
    assert len(graph.of_type("COMMIT")) == 2


@pytest.mark.parametrize(
    "breaking",
    ["missing", "not_a_repository", "no_commits", "unknown_ref", "worktree_target_gone", "no_git", "git_fails"],
)
def test_a_repository_that_cannot_be_read_removes_nothing(
    tmp_path: Path, breaking: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, _ = billing_repository(tmp_path / "repo")
    graph, store = _graph()
    _run(repo.folder, graph, store)
    nodes = dict(graph.nodes)
    folder, settings = repo.folder, {}
    expected = SourceUnavailableError
    if breaking == "missing":
        folder, expected = tmp_path / "gone", SourceNotFoundError
    elif breaking == "not_a_repository":
        folder = repo.folder / "src"  # a subfolder must not read the parent
    elif breaking == "no_commits":
        folder = GitRepo(tmp_path / "empty").folder
    elif breaking == "unknown_ref":
        settings = {"ref": "origin/nowhere"}
    elif breaking == "worktree_target_gone":
        folder = tmp_path / "worktree"
        folder.mkdir()
        (folder / ".git").write_text("gitdir: /nowhere/at/all\n", encoding="utf-8")
    elif breaking == "no_git":
        monkeypatch.setattr(repository_module.shutil, "which", lambda name: None)
    else:
        # A commit's tree is gone, so `diff-tree` fails after the listing worked.
        tree = repo.git("rev-parse", "HEAD^{tree}")
        object_file = repo.folder / ".git" / "objects" / tree[:2] / tree[2:]
        object_file.chmod(stat.S_IWUSR | stat.S_IRUSR)  # read-only, which Windows won't delete
        object_file.unlink()

    with pytest.raises(expected) as raised:
        _run(folder, graph, store, **settings)

    assert str(raised.value).endswith("Nothing was removed.")
    assert graph.nodes == nodes


def test_a_since_that_leaves_nothing_needs_confirming(billing: tuple[Path, dict[str, str]]) -> None:
    graph, store = _graph()
    _run(billing[0], graph, store)

    with pytest.raises(SourceUnavailableError, match="Found no documents"):
        _run(billing[0], graph, store, since="2099-01-01")
    assert len(graph.of_type("COMMIT")) == 8


def test_a_moved_clone_keeps_its_ids(tmp_path: Path) -> None:
    repo, _ = billing_repository(tmp_path / "repo")
    conn = connect(":memory:")
    InstanceStore(conn).create_instance("git", "git", "git", str(repo.folder), ["neo4j"], now_iso())
    keys = SourceKeyStore(conn)
    graph, store = _graph()
    _run(repo.folder, graph, store, keys=keys)
    moved = tmp_path / "moved"
    repo.folder.rename(moved)
    InstanceStore(conn).update_instance("git", now_iso(), source_path=str(moved))

    assert _outcomes(_run(moved, graph, store, keys=keys)) == {"skipped": 8}


def test_a_warning_and_state_are_not_carried_into_the_next_discovery(tmp_path: Path) -> None:
    repo, _ = billing_repository(tmp_path / "repo")
    adapter = GitSourceAdapter(_config(max_commits=2))

    adapter.discover(str(repo.folder))
    adapter.discover(str(repo.folder))

    assert len(adapter.run_warnings()) == 1


# --- branch keys -------------------------------------------------------------


@pytest.mark.parametrize(
    "subject, branch",
    [
        ("Merge branch 'feature/ABC-1'", "feature/ABC-1"),
        ("Merge branch 'feature/ABC-1' into develop", "feature/ABC-1"),
        ("Merge branch 'feature/ABC-1' of https://example.test/r", "feature/ABC-1"),
        ("Merge branch 'feature/ABC-1' of ../r into ABC-9", "feature/ABC-1"),
        ("Merge remote-tracking branch 'origin/feature/ABC-1'", "feature/ABC-1"),
        ("Merge pull request #12 from owner/feature/ABC-1", "feature/ABC-1"),
        ("Merge branches 'ABC-1' and 'ABC-2'", None),
        ("Merged PR 12: ABC-1 title", None),
        ("Merge tag 'v1'", None),
        ("Fix ABC-1", None),
    ],
)
def test_only_these_merge_subjects_name_a_branch(subject: str, branch: str | None) -> None:
    assert merged_branch(subject) == branch


def _branch_keys(folder: Path, **settings: Any) -> dict[str, list[str]]:
    """message's first line -> branch keys, for commits that have some."""
    _, commits = _read(folder, **settings)
    found = {}
    for result in commits.values():
        keys = _properties(result)["branch_issue_keys"] + _properties(result)["branch_requirement_ids"]
        if keys:
            found[_properties(result)["comment"].split("\n")[0]] = keys
    return found


def test_the_innermost_keyed_merge_wins(tmp_path: Path) -> None:
    repo = GitRepo(tmp_path / "repo")
    repo.commit("base")
    repo.branch("epic/ABC-100-BR-9")
    repo.commit("on the epic")
    repo.branch("feature/ABC-1")
    repo.commit("on the feature")
    repo.checkout("epic/ABC-100-BR-9")
    repo.merge("feature/ABC-1")
    repo.branch("wip")  # names no key, so it takes none away
    repo.commit("on wip")
    repo.checkout("epic/ABC-100-BR-9")
    repo.merge("wip")
    repo.checkout("main")
    repo.merge("epic/ABC-100-BR-9")

    found = _branch_keys(repo.folder)

    # The requirement ID, which only the outer branch names, still counts.
    assert found["on the feature"] == ["ABC-1", "BR09"]
    assert found["on the epic"] == ["ABC-100", "BR09"]
    assert found["on wip"] == ["ABC-100", "BR09"]
    assert found["Merge branch 'feature/ABC-1' into epic/ABC-100-BR-9"] == ["ABC-100", "BR09"]
    assert "base" not in found


def test_a_back_merge_gives_its_target_to_no_commit(tmp_path: Path) -> None:
    repo = GitRepo(tmp_path / "repo")
    repo.commit("base")
    repo.branch("feature/ABC-2")
    repo.commit("on the feature")
    repo.checkout("main")
    repo.commit("on main")
    repo.checkout("feature/ABC-2")
    repo.merge("main")
    repo.checkout("main")
    repo.merge("feature/ABC-2")

    found = _branch_keys(repo.folder)

    assert "on main" not in found
    assert found["on the feature"] == ["ABC-2"]


def test_two_merges_that_each_bring_a_commit_both_count(tmp_path: Path) -> None:
    repo = GitRepo(tmp_path / "repo")
    repo.commit("base")
    repo.branch("feature/ABC-1")
    repo.commit("shared work")
    repo.branch("feature/ABC-2")
    repo.commit("more work")
    repo.checkout("main")
    repo.branch("one")
    repo.merge("feature/ABC-1")
    repo.checkout("main")
    repo.branch("two")
    repo.merge("feature/ABC-2")
    repo.checkout("main")
    repo.merge("one")
    repo.merge("two")

    assert _branch_keys(repo.folder)["shared work"] == ["ABC-1", "ABC-2"]


def test_an_octopus_merge_gives_no_branch_keys(tmp_path: Path) -> None:
    repo = GitRepo(tmp_path / "repo")
    repo.commit("base", {"base": "b"})
    for name in ("feature/ABC-1", "feature/ABC-2"):
        repo.checkout("main")
        repo.branch(name)
        repo.commit(f"on {name[-1]}", {name[-5:]: name})
    repo.checkout("main")
    repo.commit("on main", {"main": "m"})
    # Under a subject the two-parent forms would read.
    repo.merge("feature/ABC-1", "feature/ABC-2", message="Merge branch 'feature/ABC-3'")

    assert _branch_keys(repo.folder) == {}


def test_patterns_and_pull_request_numbers() -> None:
    config = _config(issue_keys=[{"pattern": r"#(\d+)", "format": "AB#{}"}])
    text = without_pull_request_numbers("Fix #7 (#12)\n\nMerge pull request #13 (pull request #14) #15 (#16)")

    assert find_references(text, config.issue_keys, None).issue_keys == ("AB#15", "AB#16", "AB#7")
    overlapping = _config(issue_keys=[{"pattern": r"(?i)\b[a-z]+-\d+\b"}])
    found = find_references("br-4 and ops-5", overlapping.issue_keys, overlapping.requirement_id)
    assert (found.issue_keys, found.requirement_ids) == (("OPS-5",), ("BR04",))


@pytest.mark.parametrize("where", ["message", "branch"])
def test_a_pattern_too_slow_to_finish_names_the_commit(
    tmp_path: Path, where: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(matching, "TIME_LIMIT", 1.0)
    slow = "a" * 40 + "!"
    repo = GitRepo(tmp_path / "repo")
    bad = repo.commit("base")
    if where == "message":
        bad = repo.commit(slow)
    else:
        repo.branch(slow[:-1] + "-x")
        repo.commit("work")
        repo.checkout("main")
        bad = repo.merge(slow[:-1] + "-x")

    with pytest.raises(SourceUnavailableError) as raised:
        _read(repo.folder, issue_keys=[{"pattern": r"(a+)+$" if where == "message" else r"(a+)+\Z"}])

    assert bad[:12] in str(raised.value) and "Nothing was removed." in str(raised.value)


def test_a_script_without_a_main_guard_can_read_a_repository(
    billing: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    script = tmp_path / "read.py"
    script.write_text(
        "from app.pipeline.sources.git.adapter import GitSourceAdapter\n"
        "from app.pipeline.sources.git.config import git_config_from_dict\n"
        f"print(len(GitSourceAdapter(git_config_from_dict({CONFIG!r})).discover({str(billing[0])!r})))\n",
        encoding="utf-8",
    )
    path = os.pathsep.join(os.path.abspath(entry) for entry in sys.path)

    done = subprocess.run(
        [sys.executable, str(script)], env={**os.environ, "PYTHONPATH": path}, capture_output=True, text=True
    )

    assert done.stdout == "8\n", done.stderr


# --- the repository is untrusted ---------------------------------------------


def _program(folder: Path, marker: Path) -> str:
    """A program that records that it ran."""
    script = folder / "hostile.sh"
    script.write_text(f'#!/bin/sh\necho ran >> "{marker.as_posix()}"\nexit 1\n', encoding="utf-8", newline="\n")
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    return script.as_posix()


def test_programs_the_repository_names_are_not_run(tmp_path: Path) -> None:
    repo, shas = billing_repository(tmp_path / "repo")
    marker = tmp_path / "ran"
    program = _program(tmp_path, marker)
    for key in (
        "core.fsmonitor",
        "core.pager",
        "core.sshCommand",
        "gpg.program",
        "diff.external",
        "diff.hostile.textconv",
        "diff.hostile.command",
        "uploadpack.packObjectsHook",
        "remote.origin.uploadpack",
    ):
        repo.git("config", key, program)
    repo.git("config", "remote.origin.url", tmp_path.as_uri())
    repo.git("config", "log.showSignature", "true")
    repo.git("config", "core.hooksPath", tmp_path.as_posix())
    (repo.folder / ".git" / "info" / "attributes").write_text("* diff=hostile\n", encoding="utf-8")
    # A signed commit, which `log` would hand to gpg.program.
    tree, parent = repo.git("rev-parse", "HEAD^{tree}"), repo.git("rev-parse", "HEAD")
    signed = (
        f"tree {tree}\nparent {parent}\nauthor A <a@b> 1700100000 +0000\ncommitter A <a@b> 1700100000 +0000\n"
        "gpgsig -----BEGIN PGP SIGNATURE-----\n \n abc\n -----END PGP SIGNATURE-----\n\nsigned\n"
    )
    head = repo.git("hash-object", "-t", "commit", "-w", "--stdin", stdin=signed.encode())
    repo.git("update-ref", "refs/heads/main", head)

    result, commits = _read(repo.folder)

    assert len(commits) == 9
    assert not marker.exists()


def test_replace_refs_and_grafts_change_nothing(tmp_path: Path) -> None:
    repo, shas = billing_repository(tmp_path / "repo")
    tree = repo.git("rev-parse", f"{shas['tax']}^{{tree}}")
    forged = repo.git("commit-tree", tree, "-m", "forged OPS-999")
    repo.git("replace", shas["tax"], forged)
    (repo.folder / ".git" / "info" / "grafts").write_text(f"{shas['non_ascii']}\n", encoding="ascii")

    _, commits = _read(repo.folder)

    assert set(commits) == set(shas.values())
    assert _properties(commits[shas["tax"]])["issue_keys"] == ["ABC-1"]


@pytest.mark.parametrize("ref", ["--all", "-n1", "--output=/tmp/x", "HEAD..main", "a@example.test"])
def test_a_ref_is_never_read_as_an_option(billing: tuple[Path, dict[str, str]], ref: str) -> None:
    with pytest.raises(SourceUnavailableError, match="no commit named") as raised:
        _read(billing[0], ref=ref)

    assert "example.test" not in str(raised.value)


def test_control_characters_and_addresses_are_taken_out(tmp_path: Path) -> None:
    repo = GitRepo(tmp_path / "repo")
    tree = repo.git("hash-object", "-t", "tree", "-w", "--stdin", stdin=b"")
    raw = (
        f"tree {tree}\nauthor Ev\x1b[31mil <root@localhost> 1700000000 +0000\n"
        "committer A <a@b> 1700000000 +0000\n\n"
        "Sub\x07ject\x1b]0;x\x07 from someone@corp.example\n\nSigned-off-by: R <root@localhost>\r\n"
    ) + "x" * 20_000
    head = repo.git("hash-object", "-t", "commit", "-w", "--literally", "--stdin", stdin=raw.encode())
    repo.git("update-ref", "refs/heads/main", head)

    result, commits = _read(repo.folder)

    commit = _commit(commits[head])
    assert commit.name == f"{head[:12]} Subject]0;x from [email]"
    assert commit.properties["author"] == "Ev[31mil"
    comment = str(commit.properties["comment"])
    assert len(comment) == 10_000 and "Signed-off-by: R <[email]>" in comment
    assert not set("\x07\x1b\r") & set(comment)


def test_a_partial_clone_is_refused_and_fetches_nothing(tmp_path: Path) -> None:
    source, _ = billing_repository(tmp_path / "source")
    source.git("config", "uploadpack.allowFilter", "true")
    clone = tmp_path / "partial"
    GitRepo(tmp_path / "runner").git(
        "clone", "--quiet", "--filter=blob:none", "--no-checkout", source.folder.as_uri(), str(clone)
    )
    marker = tmp_path / "ran"
    runner = GitRepo(tmp_path / "runner2")
    runner.git("--git-dir", str(clone / ".git"), "config", "remote.origin.uploadpack", _program(tmp_path, marker))
    graph, store = _graph()
    before = sorted(p.name for p in (clone / ".git" / "objects").rglob("*"))

    with pytest.raises(SourceUnavailableError, match="partial clone"):
        _run(clone, graph, store)

    assert not marker.exists()
    assert sorted(p.name for p in (clone / ".git" / "objects").rglob("*")) == before


def test_the_repository_is_not_written_to(tmp_path: Path) -> None:
    repo, _ = billing_repository(tmp_path / "repo")

    def files() -> dict[str, int]:
        return {str(p): p.stat().st_mtime_ns for p in repo.folder.rglob("*")}

    before = files()
    _read(repo.folder)

    assert files() == before


def test_patterns_slow_on_every_commit_stop_the_run_too(
    billing: tuple[Path, dict[str, str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(matching, "TOTAL_LIMIT", 0.0)

    with pytest.raises(SourceUnavailableError, match="in all, on commit [0-9a-f]{12}"):
        _read(billing[0])


@pytest.mark.parametrize("hostile", ["<" + "@" * 20_000, "<" * 20_000, "a@" + "a." * 10_000 + "1", "a" * 20_000])
def test_a_crafted_message_does_not_stall_the_address_search(hostile: str) -> None:
    started = time.perf_counter()

    clean_message(hostile, 10_000)

    assert time.perf_counter() - started < 1.0


@pytest.mark.parametrize(
    "written, stored",
    [("2023-11-15T00:13:20Z", "2023-11-15T00:13:20+00:00"), ("2023-11-15T00:13:20+07:00", "2023-11-15T00:13:20+07:00")],
)
def test_the_committer_date_is_written_the_same_by_every_git(
    billing: tuple[Path, dict[str, str]], written: str, stored: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Git 2.56 writes UTC as `Z`; earlier ones as `+00:00`."""
    repository = repository_module.Repository(str(billing[0]))
    record = f"abc\0Dev One\0{written}\0message\0\n".encode()
    monkeypatch.setattr(repository, "_output", lambda *arguments, **options: record)

    assert repository.details(["abc"])["abc"].committed_at == stored


@pytest.mark.parametrize("clean", [lambda text: clean_message(text, 10_000), lambda text: clean_line(text, 1000)])
def test_no_part_of_an_address_is_left_at_the_cut(clean: Callable[[str], str]) -> None:
    # Replacing long addresses shortens the text to under the limit, so what
    # was cut through would show.
    text = ", ".join(f"person.number{i}@very-long-domain-name.example.test" for i in range(600))

    cleaned = clean(text)

    assert set(cleaned.split(", ")) - {"[email]"} <= {"[email", "[emai", "[ema", "[em", "[e", "["}


@pytest.mark.parametrize(
    "address",
    [
        '"o.k"@ex.com',
        '"john doe"@ex.com',
        '"a@b"@ex.com',
        '<"john doe"@localhost>',
        "o'brien@ex.com",
        "a{b}@ex.com",
        "root@[192.168.0.1]",
    ],
)
def test_an_address_in_any_form_is_replaced(address: str) -> None:
    assert clean_line(f"from {address} today").replace("<[email]>", "[email]") == "from [email] today"


@pytest.mark.parametrize(
    "hostile",
    ['"' * 200_000, '"a' * 100_000, "a@" * 100_000, ("a@" + "b." * 50 + "1 ") * 2000, "<\"" * 100_000, "x" * 1_000_000],
)
def test_a_huge_crafted_message_is_searched_quickly(hostile: str) -> None:
    started = time.perf_counter()

    clean_message(hostile, 10_000)

    assert time.perf_counter() - started < 5.0
