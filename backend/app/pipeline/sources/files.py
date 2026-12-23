"""Finding a folder source's documents, all of them or not at all (#122).

`Path.rglob` yields nothing for a folder that doesn't exist, and silently
leaves out one it can't read. The pipeline treats a document `discover` no
longer finds as removed, so either would delete graph data."""

from __future__ import annotations

import fnmatch
import os
import stat
from collections.abc import Callable
from pathlib import Path
from typing import NoReturn

from app.pipeline.sources.base import SourceUnavailableError


def _unavailable(path: object, reason: str) -> SourceUnavailableError:
    return SourceUnavailableError(f"Can't read the source folder: '{path}' {reason}. Nothing was removed.")


def find_files(
    root: str, pattern: str, descend: Callable[[tuple[str, ...]], bool] | None = None
) -> list[Path]:
    """The files under `root` whose name matches `pattern`, sorted. Symlinked
    folders aren't followed. `descend` is given a folder's path parts relative
    to `root`; one it rejects isn't opened, so it needn't be readable."""
    base = Path(root)

    def fail(error: OSError) -> NoReturn:
        raise _unavailable(error.filename, f"({error.strerror})") from error

    try:
        mode = base.stat().st_mode
    except OSError as error:
        fail(error)
    if not stat.S_ISDIR(mode):
        raise _unavailable(base, "is not a folder")

    found: list[Path] = []
    for folder, subfolders, names in os.walk(base, onerror=fail):
        if descend is not None:
            parts = Path(folder).relative_to(base).parts
            subfolders[:] = [name for name in subfolders if descend((*parts, name))]
        found.extend(Path(folder, name) for name in names if fnmatch.fnmatch(name, pattern))
    return sorted(found)
