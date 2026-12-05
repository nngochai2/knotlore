"""GitHub, through PyGithub. GitLab's `opened` state is accepted as `open`."""

from __future__ import annotations

from typing import Any

from github import Auth, Github

from ..provider import Json


class GitHubProvider:
    def __init__(self, token: str) -> None:
        self._gh = Github(auth=Auth.Token(token))

    def _repo(self, repo: str) -> Any:
        return self._gh.get_repo(repo)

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
        kwargs: dict[str, Any] = {"state": _state(state)}
        if labels:
            kwargs["labels"] = labels
        if assignee:
            kwargs["assignee"] = assignee
        result: list[Json] = []
        for issue in self._repo(repo).get_issues(**kwargs):
            if len(result) >= per_page:
                break
            if issue.pull_request is not None:  # the issues API lists pull requests too
                continue
            result.append(_issue_summary(issue))
        return result

    def get_issue(self, repo: str, number: int) -> Json:
        return _issue_detail(self._repo(repo).get_issue(number))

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
        gh_repo = self._repo(repo)
        kwargs: dict[str, Any] = {"title": title}
        if description:
            kwargs["body"] = description
        if labels:
            kwargs["labels"] = labels
        if assignees:
            kwargs["assignees"] = assignees
        if milestone_id:
            kwargs["milestone"] = gh_repo.get_milestone(milestone_id)
        return _issue_summary(gh_repo.create_issue(**kwargs))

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
        issue = self._repo(repo).get_issue(number)
        kwargs: dict[str, Any] = {}
        if title is not None:
            kwargs["title"] = title
        if description is not None:
            kwargs["body"] = description
        if labels is not None:
            kwargs["labels"] = labels
        if assignees is not None:
            kwargs["assignees"] = assignees
        if state_event == "close":
            kwargs["state"] = "closed"
        elif state_event == "reopen":
            kwargs["state"] = "open"
        issue.edit(**kwargs)
        return _issue_summary(issue)

    def close_issue(self, repo: str, number: int) -> str:
        self._repo(repo).get_issue(number).edit(state="closed")
        return f"Issue #{number} closed."

    def delete_issue(self, repo: str, number: int) -> str:
        raise ValueError(
            f"GitHub's API can't delete issues; use git_close_issue to close #{number} instead"
        )

    def link_issues(self, repo: str, number: int, target: int, link_type: str) -> str:
        self._repo(repo).get_issue(number).create_comment(f"Linked to #{target} ({link_type})")
        return f"Added a comment on #{number} referencing #{target} (GitHub has no native issue links)."

    # ── pull requests ───────────────────────────────────────────────────────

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
        gh_repo = self._repo(repo)
        merged_only = state == "merged"
        kwargs: dict[str, Any] = {"state": "closed" if merged_only else _state(state)}
        if target_branch:
            kwargs["base"] = target_branch
        if source_branch:
            # GitHub filters `head` as `owner:branch`; a bare branch matches nothing.
            kwargs["head"] = source_branch if ":" in source_branch else f"{gh_repo.owner.login}:{source_branch}"
        result: list[Json] = []
        for pr in gh_repo.get_pulls(**kwargs):
            if len(result) >= per_page:
                break
            if merged_only and pr.merged_at is None:
                continue
            if author and (pr.user is None or pr.user.login != author):
                continue
            result.append(_pr_summary(pr))
        return result

    def get_pull_request(self, repo: str, number: int) -> Json:
        return _pr_detail(self._repo(repo).get_pull(number))

    def get_pull_request_changes(self, repo: str, number: int) -> list[Json]:
        return [
            {"old_path": f.previous_filename or f.filename, "new_path": f.filename, "diff": f.patch}
            for f in self._repo(repo).get_pull(number).get_files()
        ]

    def get_pull_request_discussions(self, repo: str, number: int) -> list[Json]:
        pr = self._repo(repo).get_pull(number)
        comments = [(c, False) for c in pr.get_issue_comments()] + [(c, True) for c in pr.get_review_comments()]
        return [
            {
                "id": c.id,
                "notes": [
                    {
                        "author": c.user.login if c.user else None,
                        "body": c.body,
                        "created_at": str(c.created_at),
                        "resolvable": review,
                        "resolved": False,
                    }
                ],
            }
            for c, review in comments
        ]

    def create_pull_request_note(self, repo: str, number: int, body: str) -> Json:
        comment = self._repo(repo).get_pull(number).create_issue_comment(body)
        return {"id": comment.id, "author": comment.user.login if comment.user else None, "body": comment.body}

    def approve_pull_request(self, repo: str, number: int) -> str:
        self._repo(repo).get_pull(number).create_review(event="APPROVE")
        return f"Pull request #{number} approved."

    def merge_pull_request(
        self, repo: str, number: int, *, message: str | None, squash: bool, remove_source: bool
    ) -> str:
        pr = self._repo(repo).get_pull(number)
        kwargs: dict[str, Any] = {"merge_method": "squash" if squash else "merge"}
        if message:
            kwargs["commit_message"] = message
        pr.merge(**kwargs)
        if not remove_source:
            return f"Pull request #{number} merged."
        try:
            pr.head.repo.get_git_ref(f"heads/{pr.head.ref}").delete()
        except Exception as exc:  # the merge already happened; report, don't fail it
            return f"Pull request #{number} merged, but its branch wasn't deleted: {exc}"
        return f"Pull request #{number} merged and its branch deleted."


def _state(state: str) -> str:
    return "open" if state in ("opened", "open") else state


def _issue_summary(issue: Any) -> Json:
    return {
        "number": issue.number,
        "title": issue.title,
        "state": issue.state,
        "author": issue.user.login if issue.user else None,
        "assignees": [a.login for a in issue.assignees],
        "labels": [label.name for label in issue.labels],
        "created_at": str(issue.created_at),
        "updated_at": str(issue.updated_at),
        "web_url": issue.html_url,
    }


def _issue_detail(issue: Any) -> Json:
    return {
        **_issue_summary(issue),
        "description": issue.body,
        "milestone": issue.milestone.title if issue.milestone else None,
        "due_date": None,
        "closed_at": str(issue.closed_at) if issue.closed_at else None,
        "notes_count": issue.comments,
    }


def _pr_summary(pr: Any) -> Json:
    return {
        "number": pr.number,
        "title": pr.title,
        # `merged_at` comes with the list response; `merged` would fetch each PR again.
        "state": "merged" if pr.merged_at is not None else pr.state,
        "source_branch": pr.head.ref,
        "target_branch": pr.base.ref,
        "author": pr.user.login if pr.user else None,
        "assignees": [a.login for a in pr.assignees],
        "reviewers": [r.login for r in pr.requested_reviewers],
        "labels": [label.name for label in pr.labels],
        "draft": pr.draft,
        "created_at": str(pr.created_at),
        "updated_at": str(pr.updated_at),
        "web_url": pr.html_url,
    }


def _pr_detail(pr: Any) -> Json:
    return {
        **_pr_summary(pr),
        "description": pr.body,
        "merge_status": pr.mergeable_state,
        "sha": pr.head.sha,
        "squash": False,
        "notes_count": pr.comments,
        "changes_count": pr.changed_files,
    }
