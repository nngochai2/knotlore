"""The provider adapters' own logic, with the client libraries' objects
replaced by stand-ins: filters, state mapping, and the cases a review
caught (GitHub's `owner:branch` head filter, no per-PR refetch for the
merged state, unknown GitLab usernames)."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from git_mcp.providers.github_provider import GitHubProvider
from git_mcp.providers.gitlab_provider import GitLabProvider


class _ListedPull(SimpleNamespace):
    """A pull request as GitHub's list endpoint returns it: `merged` isn't
    in that payload, and reading it would fetch the PR again."""

    @property
    def merged(self) -> bool:
        raise AssertionError("reading .merged refetches every listed PR")


def _pull(number: int, *, merged_at: str | None = None, state: str = "closed", author: str = "ana") -> _ListedPull:
    return _ListedPull(
        number=number,
        title=f"PR {number}",
        state=state,
        merged_at=merged_at,
        head=SimpleNamespace(ref="fix", sha="abc"),
        base=SimpleNamespace(ref="main"),
        user=SimpleNamespace(login=author),
        assignees=[],
        requested_reviewers=[],
        labels=[],
        draft=False,
        created_at="2026-12-01",
        updated_at="2026-12-02",
        html_url=f"https://github.example.test/o/r/pull/{number}",
    )


class _GitHubRepo:
    def __init__(self, pulls: list[_ListedPull]) -> None:
        self.owner = SimpleNamespace(login="owner")
        self.pulls = pulls
        self.get_pulls_kwargs: dict[str, Any] = {}

    def get_pulls(self, **kwargs: Any) -> list[_ListedPull]:
        self.get_pulls_kwargs = kwargs
        return self.pulls


def _github(repo: _GitHubRepo, monkeypatch: pytest.MonkeyPatch) -> GitHubProvider:
    provider = GitHubProvider("token")
    monkeypatch.setattr(provider, "_repo", lambda name: repo)
    return provider


def _list_pulls(provider: GitHubProvider, **overrides: Any) -> list[dict[str, Any]]:
    args: dict[str, Any] = {
        "state": "opened",
        "source_branch": None,
        "target_branch": None,
        "author": None,
        "search": None,
        "per_page": 20,
    }
    args.update(overrides)
    return provider.list_pull_requests("owner/repo", **args)


def test_github_merged_filter_uses_merged_at_without_refetching(monkeypatch: pytest.MonkeyPatch) -> None:
    repo = _GitHubRepo([_pull(1, merged_at="2026-12-02"), _pull(2)])

    result = _list_pulls(_github(repo, monkeypatch), state="merged")

    assert [(p["number"], p["state"]) for p in result] == [(1, "merged")]
    assert repo.get_pulls_kwargs["state"] == "closed"


def test_github_source_branch_gets_the_owner_prefix(monkeypatch: pytest.MonkeyPatch) -> None:
    repo = _GitHubRepo([])
    provider = _github(repo, monkeypatch)

    _list_pulls(provider, source_branch="fix")
    assert repo.get_pulls_kwargs["head"] == "owner:fix"

    _list_pulls(provider, source_branch="fork-owner:fix")
    assert repo.get_pulls_kwargs["head"] == "fork-owner:fix"


def test_github_author_and_per_page_filters(monkeypatch: pytest.MonkeyPatch) -> None:
    repo = _GitHubRepo([_pull(1, author="ana"), _pull(2, author="bo"), _pull(3, author="ana")])

    result = _list_pulls(_github(repo, monkeypatch), author="ana", per_page=1)

    assert [p["number"] for p in result] == [1]


def test_github_cannot_delete_issues() -> None:
    with pytest.raises(ValueError, match="git_close_issue"):
        GitHubProvider("token").delete_issue("owner/repo", 7)


def test_gitlab_unknown_assignee_is_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    provider = GitLabProvider("https://gitlab.example.test", "token")
    users = {"ana": [SimpleNamespace(id=5)]}
    monkeypatch.setattr(
        provider, "_gl", SimpleNamespace(users=SimpleNamespace(list=lambda username, get_all: users.get(username, [])))
    )

    assert provider._user_ids(["ana"]) == [5]
    with pytest.raises(ValueError, match="'anna'"):
        provider._user_ids(["ana", "anna"])


def test_gitlab_merge_passes_its_options(monkeypatch: pytest.MonkeyPatch) -> None:
    merged: dict[str, Any] = {}
    mr = SimpleNamespace(merge=lambda **kwargs: merged.update(kwargs))
    project = SimpleNamespace(mergerequests=SimpleNamespace(get=lambda number: mr))
    provider = GitLabProvider("https://gitlab.example.test", "token")
    monkeypatch.setattr(provider, "_project", lambda repo: project)

    message = provider.merge_pull_request("g/p", 4, message="Release", squash=True, remove_source=True)

    assert message == "Merge request !4 merged."
    assert merged == {"merge_commit_message": "Release", "squash": True, "should_remove_source_branch": True}
