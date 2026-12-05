"""A fake Git provider: canned answers, and a record of every call, so the
tests can check that a gated write tool never reached the provider."""

from __future__ import annotations

from typing import Any

import pytest

from git_mcp.config import GitConfig

Json = dict[str, Any]


class FakeProvider:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, tuple[Any, ...], dict[str, Any]]] = []

    def _record(self, method: str, repo: str, *args: Any, **kwargs: Any) -> None:
        self.calls.append((method, repo, args, kwargs))

    def list_issues(self, repo: str, **kwargs: Any) -> list[Json]:
        self._record("list_issues", repo, **kwargs)
        return [{"number": 7, "title": "Export fails for BR01 invoices", "state": "opened"}]

    def get_issue(self, repo: str, number: int) -> Json:
        self._record("get_issue", repo, number)
        return {"number": number, "title": "Export fails for BR01 invoices", "description": "Steps..."}

    def create_issue(self, repo: str, **kwargs: Any) -> Json:
        self._record("create_issue", repo, **kwargs)
        return {"number": 8, "title": kwargs["title"]}

    def update_issue(self, repo: str, number: int, **kwargs: Any) -> Json:
        self._record("update_issue", repo, number, **kwargs)
        return {"number": number}

    def close_issue(self, repo: str, number: int) -> str:
        self._record("close_issue", repo, number)
        return f"Issue #{number} closed."

    def delete_issue(self, repo: str, number: int) -> str:
        self._record("delete_issue", repo, number)
        return f"Issue #{number} deleted."

    def link_issues(self, repo: str, number: int, target: int, link_type: str) -> str:
        self._record("link_issues", repo, number, target, link_type)
        return "linked"

    def list_pull_requests(self, repo: str, **kwargs: Any) -> list[Json]:
        self._record("list_pull_requests", repo, **kwargs)
        return [{"number": 3, "title": "Fix rounding", "state": "opened"}]

    def get_pull_request(self, repo: str, number: int) -> Json:
        self._record("get_pull_request", repo, number)
        return {"number": number}

    def get_pull_request_changes(self, repo: str, number: int) -> list[Json]:
        self._record("get_pull_request_changes", repo, number)
        return [{"old_path": "src/a.py", "new_path": "src/a.py", "diff": "@@ -1 +1 @@"}]

    def get_pull_request_discussions(self, repo: str, number: int) -> list[Json]:
        self._record("get_pull_request_discussions", repo, number)
        return []

    def create_pull_request_note(self, repo: str, number: int, body: str) -> Json:
        self._record("create_pull_request_note", repo, number, body)
        return {"id": 1, "body": body}

    def approve_pull_request(self, repo: str, number: int) -> str:
        self._record("approve_pull_request", repo, number)
        return "approved"

    def merge_pull_request(self, repo: str, number: int, **kwargs: Any) -> str:
        self._record("merge_pull_request", repo, number, **kwargs)
        return f"Pull request #{number} merged."


@pytest.fixture
def provider() -> FakeProvider:
    return FakeProvider()


def make_config(**overrides: Any) -> GitConfig:
    values: dict[str, Any] = {"provider": "gitlab", "token": "t", "default_repo": "group/project"}
    values.update(overrides)
    return GitConfig(**values)
