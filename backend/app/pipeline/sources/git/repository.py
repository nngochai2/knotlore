"""Reading a repository with the `git` program (ADR-0048 sections 9 to 11).

The repository is untrusted input: its own config can name programs. So only
plumbing commands run, each with the arguments and environment of section 10,
and nothing is used from a command that didn't exit with 0."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from collections.abc import Collection
from dataclasses import dataclass
from pathlib import Path

from app.pipeline.sources.base import SourceNotFoundError, SourceUnavailableError
from app.pipeline.sources.files import NOTHING_REMOVED
from app.pipeline.sources.git.text import clean_line

MINIMUM_VERSION = (2, 39)
# Seconds for one command.
TIME_LIMIT = 600
_SUBMODULE_MODE = b"160000"


@dataclass(frozen=True)
class Commit:
    sha: str
    parents: tuple[str, ...]
    # The committer date, in seconds since 1970.
    time: int


@dataclass(frozen=True)
class CommitDetail:
    author: str
    # The committer date, ISO 8601 with its offset.
    committed_at: str
    message: str


@dataclass(frozen=True)
class Change:
    # Git's letter: A, C, D, M, R or T.
    status: str
    path: str
    old_path: str = ""


def unavailable(message: str) -> SourceUnavailableError:
    return SourceUnavailableError(f"{message}{NOTHING_REMOVED}")


def _decode(raw: bytes) -> str:
    return raw.decode("utf-8", errors="replace")


def _path(raw: bytes) -> str:
    # A byte that isn't UTF-8 is written `\xNN`, so two paths stay two.
    return raw.decode("utf-8", errors="backslashreplace")


def _date(raw: bytes) -> str:
    # Git 2.56 writes UTC as `Z`, earlier ones as `+00:00`.
    date = _decode(raw)
    return f"{date[:-1]}+00:00" if date.endswith("Z") else date


def _records(output: bytes, fields: int) -> list[list[bytes]]:
    """`--format` output of NUL-ended fields, each record on a new line."""
    parts = output.split(b"\0")[:-1]
    records = [parts[i : i + fields] for i in range(0, len(parts), fields)]
    for record in records[1:]:
        record[0] = record[0].removeprefix(b"\n")
    return records


class Repository:
    """The local clone or bare repository at `folder`. Never written to."""

    def __init__(self, folder: str) -> None:
        self.folder = folder
        path = Path(os.path.abspath(folder))
        if not path.exists():
            raise SourceNotFoundError(f"Can't read the repository: '{folder}' doesn't exist.{NOTHING_REMOVED}")
        dot_git = path / ".git"
        # Always explicit: without it Git searches upwards.
        self._git_dir = str(dot_git if dot_git.exists() else path)
        program = shutil.which("git")
        if program is None:
            raise unavailable("Can't read the repository: `git` isn't installed where Knotlore runs.")
        self._program = program
        self._check_version()
        if self._run("rev-parse", "--git-dir", allow=(0, 128))[0] != 0:
            if dot_git.is_file():
                raise unavailable(
                    f"Can't read the repository: '{folder}' has a .git file that points to a folder "
                    "that isn't there, as a linked worktree or a submodule does in Docker."
                )
            raise unavailable(f"Can't read the repository: '{folder}' isn't the root of a Git repository.")

    def _environment(self) -> dict[str, str]:
        return {
            "PATH": os.environ.get("PATH", os.defpath),
            "LC_ALL": "C",
            "HOME": "/nonexistent",
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": "/dev/null",
            "GIT_NO_REPLACE_OBJECTS": "1",
            "GIT_GRAFT_FILE": "/dev/null",
            "GIT_NO_LAZY_FETCH": "1",
            "GIT_ALLOW_PROTOCOL": "",
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_OPTIONAL_LOCKS": "0",
        }

    def _execute(self, arguments: list[str], stdin: bytes) -> subprocess.CompletedProcess[bytes]:
        with tempfile.TemporaryDirectory() as empty:
            try:
                return subprocess.run(
                    [self._program, *arguments],
                    input=stdin,
                    capture_output=True,
                    cwd=empty,
                    env=self._environment(),
                    timeout=TIME_LIMIT,
                    check=False,
                )
            except subprocess.TimeoutExpired as exc:
                raise unavailable(f"Git took more than {TIME_LIMIT} s on '{self.folder}'.") from exc
            except OSError as exc:
                raise unavailable(f"Couldn't run `git`: {exc.strerror}.") from exc

    def _run(
        self, command: str, *arguments: str, stdin: bytes = b"", allow: tuple[int, ...] = (0,)
    ) -> tuple[int, bytes]:
        completed = self._execute(
            [
                "--no-pager",
                f"--git-dir={self._git_dir}",
                "-c", f"safe.directory={self._git_dir}",
                "-c", "core.fsmonitor=false",
                "-c", "core.hooksPath=/dev/null",
                "-c", "core.commitGraph=false",
                "-c", "protocol.allow=never",
                "-c", "advice.graftFileDeprecated=false",
                command,
                *arguments,
            ],
            stdin,
        )
        if completed.returncode not in allow:
            lines = _decode(completed.stderr).strip().splitlines()
            said = clean_line(lines[-1], 300) if lines else f"exit code {completed.returncode}"
            raise unavailable(f"Git couldn't read '{self.folder}': {said}.")
        return completed.returncode, completed.stdout

    def _output(self, command: str, *arguments: str, stdin: bytes = b"") -> bytes:
        return self._run(command, *arguments, stdin=stdin)[1]

    def _check_version(self) -> None:
        found = re.search(rb"version (\d+)\.(\d+)", self._output("--version"))
        if found is None:
            raise unavailable("Couldn't tell which version of `git` is installed.")
        version = int(found[1]), int(found[2])
        if version < MINIMUM_VERSION:
            need = ".".join(map(str, MINIMUM_VERSION))
            raise unavailable(f"Git {need} or later is required; this is {version[0]}.{version[1]}.")

    def is_partial_clone(self) -> bool:
        code, output = self._run(
            "config",
            "--null",
            "--get-regexp",
            r"^(extensions\.partialclone|remote\..*\.(promisor|partialclonefilter))$",
            allow=(0, 1),
        )
        if code == 1:
            return False
        for entry in output.split(b"\0")[:-1]:
            name, _, value = entry.partition(b"\n")
            if not name.endswith(b".promisor") or value.lower() not in (b"false", b"no", b"off", b"0"):
                return True
        return False

    def tip(self, ref: str) -> str:
        """The commit `ref` names."""
        code, output = self._run(
            "rev-parse", "--verify", "--quiet", "--end-of-options", f"{ref}^{{commit}}", allow=(0, 1, 128)
        )
        if code != 0:
            if not self._output("rev-list", "--max-count=1", "--all"):
                raise unavailable(f"The repository at '{self.folder}' has no commits.")
            raise unavailable(f"The repository at '{self.folder}' has no commit named '{clean_line(ref, 200)}'.")
        return _decode(output).strip()

    def shallow_boundary(self) -> frozenset[str] | None:
        """The oldest commits of a shallow clone, which appear to have no
        parent; None if the clone isn't shallow."""
        if self._output("rev-parse", "--is-shallow-repository").strip() != b"true":
            return None
        path = _decode(self._output("rev-parse", "--git-path", "shallow")).rstrip("\n")
        try:
            return frozenset(Path(path).read_text(encoding="ascii").split())
        except (OSError, UnicodeDecodeError) as exc:
            raise unavailable(f"Couldn't read which commits the shallow clone at '{self.folder}' ends at.") from exc

    def history(self, tip: str) -> list[Commit]:
        """Every commit `tip` reaches, each before its parents."""
        output = self._output(
            "rev-list", "--topo-order", "--no-commit-header", "--format=%H%x00%P%x00%ct%x00", tip
        )
        return [
            Commit(_decode(sha), tuple(_decode(parents).split()), int(time) if time.isdigit() else 0)
            for sha, parents, time in _records(output, 3)
        ]

    def merge_subjects(self, tip: str) -> dict[str, str]:
        output = self._output(
            "rev-list", "--merges", "--no-commit-header", "--encoding=UTF-8", "--format=%H%x00%s%x00", tip
        )
        return {_decode(sha): _decode(subject) for sha, subject in _records(output, 2)}

    def details(self, shas: Collection[str]) -> dict[str, CommitDetail]:
        """`shas` are ones Git returned."""
        if not shas:
            return {}
        output = self._output(
            "rev-list",
            "--no-walk=unsorted",
            "--stdin",
            "--no-commit-header",
            "--encoding=UTF-8",
            "--format=%H%x00%an%x00%cI%x00%B%x00",
            stdin="".join(f"{sha}\n" for sha in shas).encode(),
        )
        return {
            _decode(sha): CommitDetail(_decode(author), _date(date), _decode(message))
            for sha, author, date, message in _records(output, 4)
        }

    def changes(self, shas: Collection[str]) -> dict[str, list[Change]]:
        """What each commit changed against its parent, or added if it has
        none. Submodules are left out; so is a commit that changed nothing.
        One process for all of them."""
        if not shas:
            return {}
        output = self._output(
            "diff-tree",
            "--stdin",
            "-r",
            "-z",
            "--root",
            "-M50%",
            "-l1000",
            "--no-ext-diff",
            "--no-textconv",
            stdin="".join(f"{sha}\n" for sha in shas).encode(),
        )
        found: dict[str, list[Change]] = {}
        current: list[Change] = []
        tokens = iter(output.split(b"\0")[:-1])
        for token in tokens:
            if not token.startswith(b":"):
                current = found.setdefault(_decode(token), [])
                continue
            old_mode, new_mode, _old, _new, status = token[1:].split(b" ")
            letter = _decode(status[:1])
            path, old_path = _path(next(tokens)), ""
            if letter in ("R", "C"):
                old_path, path = path, _path(next(tokens))
            if _SUBMODULE_MODE not in (old_mode, new_mode):
                current.append(Change(letter, path, old_path))
        return found
