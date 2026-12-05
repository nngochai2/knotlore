"""GitLab, through python-gitlab. Issues by IID, merge requests as pull
requests."""

from __future__ import annotations

from typing import Any

import gitlab

from ..provider import Json


class GitLabProvider:
    def __init__(self, url: str, token: str, *, ssl_verify: bool = True) -> None:
        self._gl = gitlab.Gitlab(url, private_token=token, ssl_verify=ssl_verify)

    def _project(self, repo: str) -> Any:
        return self._gl.projects.get(repo)

    # ── issues ──────────────────────────────────────────────────────────────

    def list_issues(
        self,
        repo: str,
        *,
        state: str,
        labels: list[str] | None,
        assignee: str | None,
        search: str | None,
        per_page: int,
    ) -> list[Json]:
        kwargs: dict[str, Any] = {"state": "opened" if state == "open" else state, "per_page": per_page}
        if labels:
            kwargs["labels"] = labels
        if assignee:
            kwargs["assignee_username"] = assignee
        if search:
            kwargs["search"] = search
        return [_issue_summary(i) for i in self._project(repo).issues.list(get_all=False, **kwargs)]

    def get_issue(self, repo: str, number: int) -> Json:
        return _issue_detail(self._project(repo).issues.get(number))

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
    ) -> Json:
        data: dict[str, Any] = {"title": title}
        if description:
            data["description"] = description
        if labels:
            data["labels"] = labels
        if assignees:
            data["assignee_ids"] = self._user_ids(assignees)
        if milestone_id:
            data["milestone_id"] = milestone_id
        if due_date:
            data["due_date"] = due_date
        return _issue_summary(self._project(repo).issues.create(data))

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
    ) -> Json:
        issue = self._project(repo).issues.get(number)
        if title is not None:
            issue.title = title
        if description is not None:
            issue.description = description
        if labels is not None:
            issue.labels = labels
        if state_event:
            issue.state_event = state_event
        if assignees is not None:
            issue.assignee_ids = self._user_ids(assignees)
        issue.save()
        return _issue_summary(issue)

    def close_issue(self, repo: str, number: int) -> str:
        issue = self._project(repo).issues.get(number)
        issue.state_event = "close"
        issue.save()
        return f"Issue #{number} closed."

    def delete_issue(self, repo: str, number: int) -> str:
        self._project(repo).issues.get(number).delete()
        return f"Issue #{number} deleted."

    def link_issues(self, repo: str, number: int, target: int, link_type: str) -> str:
        project = self._project(repo)
        project.issues.get(number).links.create(
            {"target_project_id": project.id, "target_issue_iid": target, "link_type": link_type}
        )
        return f"Issue #{number} linked to #{target} ({link_type})."

    # ── merge requests ──────────────────────────────────────────────────────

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
    ) -> list[Json]:
        kwargs: dict[str, Any] = {"state": "opened" if state == "open" else state, "per_page": per_page}
        if source_branch:
            kwargs["source_branch"] = source_branch
        if target_branch:
            kwargs["target_branch"] = target_branch
        if author:
            kwargs["author_username"] = author
        if search:
            kwargs["search"] = search
        return [_mr_summary(mr) for mr in self._project(repo).mergerequests.list(get_all=False, **kwargs)]

    def get_pull_request(self, repo: str, number: int) -> Json:
        return _mr_detail(self._project(repo).mergerequests.get(number))

    def get_pull_request_changes(self, repo: str, number: int) -> list[Json]:
        mr = self._project(repo).mergerequests.get(number)
        return [
            {"old_path": c.get("old_path"), "new_path": c.get("new_path"), "diff": c.get("diff")}
            for c in mr.changes().get("changes", [])
        ]

    def get_pull_request_discussions(self, repo: str, number: int) -> list[Json]:
        mr = self._project(repo).mergerequests.get(number)
        return [
            {
                "id": d.id,
                "notes": [
                    {
                        "author": (note.get("author") or {}).get("username"),
                        "body": note.get("body"),
                        "created_at": note.get("created_at"),
                        "resolvable": note.get("resolvable"),
                        "resolved": note.get("resolved"),
                    }
                    for note in d.attributes.get("notes", [])
                ],
            }
            for d in mr.discussions.list(get_all=True)
        ]

    def create_pull_request_note(self, repo: str, number: int, body: str) -> Json:
        note = self._project(repo).mergerequests.get(number).notes.create({"body": body})
        return {"id": note.id, "author": (note.author or {}).get("username"), "body": note.body}

    def approve_pull_request(self, repo: str, number: int) -> str:
        self._project(repo).mergerequests.get(number).approve()
        return f"Merge request !{number} approved."

    def merge_pull_request(
        self, repo: str, number: int, *, message: str | None, squash: bool, remove_source: bool
    ) -> str:
        kwargs: dict[str, Any] = {}
        if message:
            kwargs["merge_commit_message"] = message
        if squash:
            # Not a named parameter of `merge()`: python-gitlab sends it as a
            # query parameter, which GitLab's merge endpoint accepts too.
            kwargs["squash"] = True
        if remove_source:
            kwargs["should_remove_source_branch"] = True
        self._project(repo).mergerequests.get(number).merge(**kwargs)
        return f"Merge request !{number} merged."

    def _user_ids(self, usernames: list[str]) -> list[int]:
        """GitLab user ids for `usernames`. An unknown name is an error, not
        skipped: a typo would otherwise unassign people without a word."""
        ids: list[int] = []
        for username in usernames:
            users = self._gl.users.list(username=username, get_all=False)
            if not users:
                raise ValueError(f"no GitLab user named {username!r}")
            ids.append(int(users[0].id))
        return ids


def _issue_summary(issue: Any) -> Json:
    return {
        "number": issue.iid,
        "title": issue.title,
        "state": issue.state,
        "author": (issue.author or {}).get("username"),
        "assignees": [a.get("username") for a in (issue.assignees or [])],
        "labels": issue.labels,
        "created_at": issue.created_at,
        "updated_at": issue.updated_at,
        "web_url": issue.web_url,
    }


def _issue_detail(issue: Any) -> Json:
    return {
        **_issue_summary(issue),
        "description": issue.description,
        "milestone": issue.milestone.get("title") if issue.milestone else None,
        "due_date": getattr(issue, "due_date", None),
        "closed_at": getattr(issue, "closed_at", None),
        "notes_count": issue.user_notes_count,
    }


def _mr_summary(mr: Any) -> Json:
    return {
        "number": mr.iid,
        "title": mr.title,
        "state": mr.state,
        "source_branch": mr.source_branch,
        "target_branch": mr.target_branch,
        "author": (mr.author or {}).get("username"),
        "assignees": [a.get("username") for a in (mr.assignees or [])],
        "reviewers": [r.get("username") for r in (getattr(mr, "reviewers", None) or [])],
        "labels": mr.labels,
        "draft": mr.draft,
        "created_at": mr.created_at,
        "updated_at": mr.updated_at,
        "web_url": mr.web_url,
    }


def _mr_detail(mr: Any) -> Json:
    return {
        **_mr_summary(mr),
        "description": mr.description,
        "merge_status": mr.merge_status,
        "sha": mr.sha,
        "squash": mr.squash,
        "notes_count": mr.user_notes_count,
        "changes_count": getattr(mr, "changes_count", None),
    }
