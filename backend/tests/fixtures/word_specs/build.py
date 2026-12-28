"""Write the Word files and their expected requirements (#180).

From `backend/`:

    uv run --locked --extra dev python -m tests.fixtures.word_specs.build

The output is committed. `tests/test_word_specs.py` fails when it differs from
what this writes.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from . import held_out, tuning
from .writer import Spec, Writer

HERE = Path(__file__).resolve().parent
SETS: dict[str, list[Spec]] = {"tuning": tuning.SPECS, "held_out": held_out.SPECS}


def build(target: Path) -> None:
    """Rewrite both sets under `target`: `<set>/` and `<set>.expected.json`."""
    for set_name, specs in SETS.items():
        folder = target / set_name
        if folder.exists():
            shutil.rmtree(folder)
        documents: dict[str, object] = {}
        for spec in specs:
            writer = Writer()
            spec.write(writer)
            path = folder / spec.path
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(writer.to_bytes())
            documents[spec.path] = {
                "layout": spec.layout,
                "language": spec.language,
                "requirements": writer.requirements,
            }
        expected = json.dumps({"documents": documents}, indent=2, ensure_ascii=False, sort_keys=True) + "\n"
        (target / f"{set_name}.expected.json").write_text(expected, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    build(HERE)
