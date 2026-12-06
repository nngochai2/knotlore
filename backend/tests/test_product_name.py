"""No user-facing "Loom" left after the rename to Knotlore (#36, ADR-0027).

Covers what a user sees: the UI source, the page title, the README and the
API's title. ADRs keep their history, and internal names (docstrings, the
NAA-vs-Loom golden-fixture parity tests) are out of scope.
"""

from __future__ import annotations

import re
from pathlib import Path

from app.main import create_app

REPO = Path(__file__).resolve().parents[2]
# Case-sensitive on purpose: lowercase paths and file names such as
# `prototype/loom-ui-flow` and the README's `loom.sqlite3` upgrade note
# stay; only the product name is caught.
_LOOM = re.compile(r"\bLoom\b")


def _user_facing_files() -> list[Path]:
    frontend = REPO / "frontend"
    files = [REPO / "README.md", frontend / "index.html"]
    files += [p for p in (frontend / "src").rglob("*") if p.suffix in {".ts", ".tsx", ".css"}]
    return files


def test_no_user_facing_loom_strings() -> None:
    leftovers = [
        f"{path.relative_to(REPO)}:{number}: {line.strip()}"
        for path in _user_facing_files()
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if _LOOM.search(line)
    ]

    assert leftovers == [], "user-facing 'Loom' left after the rename (#36):\n" + "\n".join(leftovers)


def test_the_api_is_titled_knotlore(tmp_path: Path) -> None:
    app = create_app(db_path=str(tmp_path / "knotlore.sqlite3"), configs_dir=str(tmp_path / "configs"))

    assert app.title == "Knotlore"


def test_no_code_reads_a_loom_setting() -> None:
    """The LOOM_* settings were renamed to KNOTLORE_* with no fallback (#36),
    so reading one again would silently fall back to a default."""
    roots = [REPO / "backend" / "app", REPO / "backend" / "cli.py", REPO / "backend" / "Dockerfile"]
    files = [p for root in roots for p in ([root] if root.is_file() else root.rglob("*.py"))]
    hits = [
        f"{path.relative_to(REPO)}:{number}"
        for path in files
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if "LOOM_" in line
    ]

    assert hits == [], "LOOM_* setting still read; use KNOTLORE_* (#36): " + ", ".join(hits)
