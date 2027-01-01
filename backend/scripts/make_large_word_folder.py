"""Make a large folder of invented Word specs, and time a dry run over it (#222).

    python scripts/make_large_word_folder.py FOLDER          make the documents
    python scripts/make_large_word_folder.py FOLDER --time   also time a run

The same documents every time: long prose, several tables a document, and six
layouts. Run from `backend/`, with the repository root on PYTHONPATH. Nothing
is written anywhere but FOLDER.
"""

from __future__ import annotations

import argparse
import random
import time
from pathlib import Path
from typing import Any

from docx import Document as DocxDocument

from app.pipeline.core import Pipeline
from app.pipeline.rules.schema import rule_file_from_dict
from app.pipeline.sinks.dryrun import DryRunSink
from app.pipeline.sources.docx import DocxSourceAdapter

DOCUMENTS = 90
WORDS = (
    "the system records each arrival desk ticket report window ledger parcel clerk route vessel signal "
    "before after within shall may stored shown when every operator daily"
).split()

RULES: dict[str, Any] = {
    "name": "Large invented folder",
    "node_label": "REQUIREMENT",
    "id_pattern": r"^(?P<prefix>ANF|AR|BR|FR|NFR|UC|WH)[-\s]*(?P<number>\d+)$",
    "id_format": "{prefix}-{number:02d}",
    "layouts": [
        {"id": "ly-ref", "name": "Ref tables", "kind": "table", "id_headers": ["Ref"], "text_headers": ["Statement"]},
        {"id": "ly-ken", "name": "Kennung", "kind": "table", "id_headers": ["Kennung"], "text_headers": ["Anforderung"]},
        {"id": "ly-card", "name": "Cards", "kind": "card", "id_labels": ["ID"], "text_labels": ["Description"]},
        {"id": "ly-id", "name": "ID tables", "kind": "table", "id_headers": ["ID"]},
        {"id": "ly-head", "name": "Headings", "kind": "heading"},
        {"id": "ly-line", "name": "Lists", "kind": "paragraph"},
    ],
}


def make(folder: Path) -> None:
    rng = random.Random(222)

    def sentence(low: int, high: int) -> str:
        return " ".join(rng.choice(WORDS) for _ in range(rng.randint(low, high))).capitalize() + "."

    folder.mkdir(parents=True, exist_ok=True)
    for number in range(DOCUMENTS):
        document = DocxDocument()
        listed = 0
        for section in range(8):
            document.add_heading(f"{section + 1} {sentence(2, 4)}", 1)
            for _ in range(14):
                document.add_paragraph(" ".join(sentence(10, 20) for _ in range(rng.randint(2, 4))))
            for _ in range(3):
                listed += 1
                document.add_paragraph(f"FR-{listed} {sentence(8, 16)}", style="List Bullet")
            # No pattern covers all of this ID, so it is reported.
            document.add_paragraph(f"FR-{listed}.2 {sentence(3, 6)}")
            document.add_heading(f"NFR-{number * 100 + section} {sentence(2, 5)}", 2)
            document.add_paragraph(sentence(20, 30))
            id_header, text_header, prefix = [
                ("ID", "Requirement", "BR"),
                ("Ref", "Statement", "AR"),
                ("Kennung", "Anforderung", "WH"),
                ("Item", "Qty", "PN"),  # read by no layout
            ][section % 4]
            table = document.add_table(rows=9, cols=3)
            for column, header in enumerate((id_header, text_header, "Priority")):
                table.cell(0, column).text = header
            for row in range(1, 9):
                table.cell(row, 0).text = f"{prefix}-{number}{section}{row}"
                table.cell(row, 1).text = sentence(10, 25)
                table.cell(row, 2).text = "High"
            if section % 3 == 0:
                card = document.add_table(rows=3, cols=2)
                rows = [("ID", f"UC-{number}{section}"), ("Description", sentence(15, 30)), ("Actor", "Clerk")]
                for row, (label, value) in enumerate(rows):
                    card.cell(row, 0).text = label
                    card.cell(row, 1).text = value
        document.save(str(folder / f"spec_{number:02d}.docx"))


def time_run(folder: Path) -> None:
    config = rule_file_from_dict(RULES)
    sink = DryRunSink()
    started = time.perf_counter()
    Pipeline().run(DocxSourceAdapter(config), str(folder), [sink], config, lambda *_: None)
    seconds = time.perf_counter() - started
    results = sink.results.values()
    requirements = sum(len(result.entities) for result in results)
    missed = sum(len(result.unread_ids) for result in results)
    print(f"{len(results)} documents, {requirements} requirements, {missed} missed IDs, {seconds:.1f} s")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--time", action="store_true", help="time a dry run over the folder")
    args = parser.parse_args()
    if not any(args.folder.glob("*.docx")):
        make(args.folder)
    if args.time:
        time_run(args.folder)


if __name__ == "__main__":
    main()
