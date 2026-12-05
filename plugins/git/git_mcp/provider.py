"""What a Git hosting provider offers the tools, and the factory that picks
one from the config.

Every method takes the repository id (`owner/repo` on GitHub; a project id
or `group/project` on GitLab) and returns plain JSON-ready data, so the
tools never touch python-gitlab or PyGithub objects and tests can use a
fake provider. Methods are synchronous; the tools run them in a worker
thread.
"""

from __future__ import annotations

from typing import Any, Protocol

from .config import GitConfig

Json = dict[str, Any]


class GitProvider(Protocol):
    # ── issues ──
    def list_issues(
        self,
        repo: str,
        *,
        state: str,
        labels: list[str] | None,
        assignee: str | None,
        search: str | None,
        per_page: int,
    ) -> list[Json]: ...

    def get_issue(self, repo: str, number: int) -> Json: ...

    def create_issue(
        self,
        repo: str,
        *,
        title: str,
        description: str | None,
        labels: list[str] | None,
        assignees: list[str] | None,
        milestone_id: int | None,
        due_date: str | None,
    ) -> Json: ...

    def update_issue(
        self,
        repo: str,
        number: int,
        *,
        title: str | None,
        description: str | None,
        labels: list[str] | None,
        state_event: str | None,
        assignees: list[str] | None,
    ) -> Json: ...

    def close_issue(self, repo: str, number: int) -> str: ...

    def delete_issue(self, repo: str, number: int) -> str: ...

    def link_issues(self, repo: str, number: int, target: int, link_type: str) -> str: ...

    # ── pull / merge requests ──
    def list_pull_requests(
        self,
        repo: str,
        *,
        state: str,
        source_branch: str | None,
        target_branch: str | None,
        author: str | None,
        search: str | None,
        per_page: int,
    ) -> list[Json]: ...

    def get_pull_request(self, repo: str, number: int) -> Json: ...

    def get_pull_request_changes(self, repo: str, number: int) -> list[Json]: ...

    def get_pull_request_discussions(self, repo: str, number: int) -> list[Json]: ...

    def create_pull_request_note(self, repo: str, number: int, body: str) -> Json: ...

    def approve_pull_request(self, repo: str, number: int) -> str: ...

    def merge_pull_request(
        self, repo: str, number: int, *, message: str | None, squash: bool, remove_source: bool
    ) -> str: ...


def make_provider(config: GitConfig) -> GitProvider:
    if config.provider == "github":
        from .providers.github_provider import GitHubProvider

        return GitHubProvider(config.token)
    from .providers.gitlab_provider import GitLabProvider

    return GitLabProvider(config.gitlab_url, config.token, ssl_verify=config.ssl_verify)
