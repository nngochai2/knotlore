"""Synthetic Git repositories, built by the tests because a `.git` folder can't
be committed. Names and dates are fixed, so the SHAs are the same everywhere."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

AUTHOR = "Dev One"
EMAIL = "dev.one@example.test"
_START = 1_700_000_000  # 2023-11-14


class GitRepo:
    """A repository at `folder`, on branch `main`."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.commits = 0
        folder.mkdir(parents=True, exist_ok=True)
        self.git("init", "--quiet", "--initial-branch=main")

    def environment(self, at: int | None = None, offset: str = "+0000") -> dict[str, str]:
        date = f"{_START + 3600 * (self.commits if at is None else at)} {offset}"
        return {
            "PATH": os.environ["PATH"],
            "HOME": str(self.folder),
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_AUTHOR_NAME": AUTHOR,
            "GIT_AUTHOR_EMAIL": EMAIL,
            "GIT_AUTHOR_DATE": date,
            "GIT_COMMITTER_NAME": AUTHOR,
            "GIT_COMMITTER_EMAIL": EMAIL,
            "GIT_COMMITTER_DATE": date,
        }

    def git(
        self, *arguments: str, stdin: bytes | None = None, at: int | None = None, offset: str = "+0000"
    ) -> str:
        done = subprocess.run(
            ["git", "-c", "core.autocrlf=false", "-c", "protocol.file.allow=always", *arguments],
            cwd=self.folder,
            env=self.environment(at, offset),
            input=stdin,
            capture_output=True,
            check=True,
        )
        return done.stdout.decode("utf-8", errors="replace").strip()

    def write(self, files: dict[str, str | None]) -> None:
        """Writes each file, or deletes it for None."""
        for name, content in files.items():
            path = self.folder / name
            if content is None:
                path.unlink()
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(content, encoding="utf-8", newline="\n")

    def commit(
        self,
        message: str,
        files: dict[str, str | None] | None = None,
        *,
        at: int | None = None,
        offset: str = "+0000",
    ) -> str:
        """`at` is the commit's time in hours from the start, out of order if
        wanted; `offset` the UTC offset it was made in."""
        self.commits += 1
        self.write(files or {})
        self.git("add", "--all")
        self.git("commit", "--quiet", "--allow-empty", "--message", message, at=at, offset=offset)
        return self.git("rev-parse", "HEAD")

    def branch(self, name: str) -> None:
        self.git("checkout", "--quiet", "-b", name)

    def checkout(self, name: str) -> None:
        self.git("checkout", "--quiet", name)

    def merge(self, *names: str, message: str | None = None) -> str:
        self.commits += 1
        how = ["--message", message] if message else ["--no-edit"]
        self.git("merge", "--quiet", "--no-ff", *how, *names)
        return self.git("rev-parse", "HEAD")


def _body(name: str) -> str:
    # Long enough, and each its own, for rename detection to follow one.
    return "".join(f"// {name} line {n}\n" for n in range(20))


def billing_repository(folder: Path) -> tuple[GitRepo, dict[str, str]]:
    """A small billing project: the repository and its SHAs by what each does."""
    repo = GitRepo(folder)
    shas = {}
    shas["module"] = repo.commit(
        "Add the billing module (BR-1)",
        {
            "src/Billing/Invoice.cs": _body("Invoice"),
            "src/Billing/Legacy.cs": _body("Legacy"),
            "docs/readme.md": "# Billing\n",
        },
    )
    shas["tax"] = repo.commit(
        "ABC-1: tax rule for br 2\n\nCo-authored-by: Dev Two <dev.two@example.test>",
        {"src/Billing/TaxRule.cs": _body("TaxRule"), "src/Billing/Invoice.cs": _body("Invoice") + "// tax\n"},
    )
    repo.branch("feature/ABC-2-rounding")
    shas["rounding"] = repo.commit("Round totals", {"src/Billing/Rounding.cs": _body("Rounding")})
    repo.checkout("main")
    shas["no_key"] = repo.commit("Tidy the readme", {"docs/readme.md": "# Billing\n\nInvoices.\n"})
    shas["merge"] = repo.merge("feature/ABC-2-rounding")
    repo.git("mv", "src/Billing/TaxRule.cs", "src/Billing/Tax.cs")
    shas["rename"] = repo.commit("OPS-7 rename the tax rule")
    shas["delete"] = repo.commit("Remove the legacy code (#12)", {"src/Billing/Legacy.cs": None})
    shas["non_ascii"] = repo.commit("AB#42 add transfers", {"src/Billing/Überweisung.cs": _body("Transfer")})
    return repo, shas


def shallow_clone(source: Path, folder: Path, depth: int) -> None:
    GitRepo(folder.parent / f"{folder.name}-runner").git(
        "clone", "--quiet", f"--depth={depth}", source.as_uri(), str(folder)
    )
