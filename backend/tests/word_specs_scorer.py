"""Score extracted requirements against the Word test set (#180).

From `backend/`:

    # today's "Suggest from a folder", one draft for the whole set
    uv run --locked --extra dev python -m tests.word_specs_scorer
    # one draft per layout, as if each layout had a folder of its own
    uv run --locked --extra dev python -m tests.word_specs_scorer --by-layout
    # a rule file, written by hand or by an assistant
    uv run --locked --extra dev python -m tests.word_specs_scorer --config rules.yml

The tuning set is scored unless `--set held_out` is given. See
`tests/fixtures/word_specs/README.md`.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
import tempfile
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))  # `kg-schema`, which the rule engine imports

from app.pipeline.rules.schema import RuleFile, load_rule_file, rule_file_from_dict  # noqa: E402
from app.pipeline.sources.docx import DocxSourceAdapter  # noqa: E402
from app.pipeline.suggest import suggest_config  # noqa: E402
from app.pipeline.suggest.types import Limits  # noqa: E402

WORD_SPECS = Path(__file__).resolve().parent / "fixtures" / "word_specs"
SET_NAMES = ("tuning", "held_out")
# The whole set, whatever the machine's speed: a score must not depend on either limit.
NO_LIMITS = Limits(max_docx=10_000, seconds=3600.0)


@dataclass(frozen=True)
class Requirement:
    """One requirement as extracted: `document` is its path in the set, with `/`."""

    document: str
    req_id: str
    text: str


@dataclass(frozen=True)
class Score:
    """The counts for one layout, or for a whole set."""

    expected: int = 0
    found: int = 0
    extracted: int = 0
    wrong_text: int = 0

    @property
    def wrong(self) -> int:
        """Extracted, but not a requirement of that document."""
        return self.extracted - self.found

    @property
    def found_share(self) -> float | None:
        return self.found / self.expected if self.expected else None

    @property
    def wrong_share(self) -> float:
        """Of what was extracted: nothing extracted is nothing wrong."""
        return self.wrong / self.extracted if self.extracted else 0.0

    @property
    def wrong_text_share(self) -> float | None:
        """Of what was found."""
        return self.wrong_text / self.found if self.found else None

    def __add__(self, other: Score) -> Score:
        return Score(
            self.expected + other.expected,
            self.found + other.found,
            self.extracted + other.extracted,
            self.wrong_text + other.wrong_text,
        )


def load_expected(set_name: str) -> dict[str, Any]:
    """The set's documents by path: `layout`, `language` and `requirements`."""
    path = WORD_SPECS / f"{set_name}.expected.json"
    documents: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))["documents"]
    return documents


def id_key(req_id: str) -> str:
    """An ID without the differences an `id_format` makes: `br_1`, `BR-01`
    and `BR01` are one requirement, `3.2.1` and `32.1` are not."""
    plain = re.sub(r"[\s_\-]", "", req_id).upper()
    return re.sub(r"\d+", lambda m: str(int(m.group())), plain)


def _same_text(left: str, right: str) -> bool:
    return left.split() == right.split()


def score(extracted: Iterable[Requirement], documents: dict[str, Any]) -> dict[str, Score]:
    """Scores by layout, for the documents of one set.

    A requirement is found when its document yields its ID, however spelt.
    What is left over is wrong: an ID the document doesn't define, or a second
    spelling of one already counted. Rows written under one ID replace each
    other, as they do in the graph, so the last one's text is the one judged."""
    by_document: dict[str, dict[str, str]] = {path: {} for path in documents}
    for requirement in extracted:
        if requirement.document not in by_document:
            raise ValueError(f"{requirement.document!r} is not a document of this set")
        by_document[requirement.document][requirement.req_id] = requirement.text

    scores: dict[str, Score] = {}
    for path, document in documents.items():
        wanted = {id_key(r["id"]): r["text"] for r in document["requirements"]}
        found = wrong_text = 0
        unmatched = dict(wanted)
        for req_id, text in by_document[path].items():
            expected_text = unmatched.pop(id_key(req_id), None)
            if expected_text is None:
                continue
            found += 1
            wrong_text += not _same_text(text, expected_text)
        this = Score(len(wanted), found, len(by_document[path]), wrong_text)
        layout = document["layout"]
        scores[layout] = scores.get(layout, Score()) + this
    return scores


def total(scores: Iterable[Score]) -> Score:
    return sum(scores, Score())


def extract(folder: Path, rule_file: RuleFile) -> list[Requirement]:
    """What the Word adapter reads from `folder` with these rules, as a run would."""
    adapter = DocxSourceAdapter(rule_file)
    requirements = []
    for doc in adapter.discover(str(folder)):
        for entity in adapter.extract(adapter.load(doc), None).entities:
            req_id, body = entity.properties["req_id"], entity.properties["body"]
            requirements.append(Requirement(doc.label, str(req_id), str(body)))
    return requirements


def suggested(folder: Path) -> tuple[RuleFile, list[Requirement]]:
    """The draft "Suggest from a folder" gives for `folder`, as it is opened
    (unticked suggestions left out), and what it reads from that folder."""
    rule_file = rule_file_from_dict(suggest_config("docx", str(folder), NO_LIMITS).proposal.draft)
    return rule_file, extract(folder, rule_file)


def suggested_by_layout(folder: Path, documents: dict[str, Any]) -> tuple[dict[str, str], list[Requirement]]:
    """One draft per layout, each from a folder holding only that layout's
    documents. Also returns each draft's `id_pattern`, by layout."""
    patterns: dict[str, str] = {}
    requirements: list[Requirement] = []
    for layout in sorted({d["layout"] for d in documents.values()}):
        with tempfile.TemporaryDirectory() as temporary:
            for path, document in documents.items():
                if document["layout"] == layout:
                    copy = Path(temporary) / path
                    copy.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(folder / path, copy)
            rule_file, read = suggested(Path(temporary))
        patterns[layout] = rule_file.id_pattern
        requirements += read
    return patterns, requirements


def _share(part: int, share: float | None) -> str:
    return "–" if share is None else f"{share:.0%} ({part})"


def report(scores: dict[str, Score]) -> str:
    """A Markdown table, one row per layout and one for them all."""
    lines = ["| Layout | Expected | Found | Wrong | Wrong text |", "|---|---:|---:|---:|---:|"]
    for layout, s in [*sorted(scores.items()), ("**all**", total(scores.values()))]:
        lines.append(
            f"| {layout} | {s.expected} | {_share(s.found, s.found_share)} "
            f"| {_share(s.wrong, s.wrong_share)} | {_share(s.wrong_text, s.wrong_text_share)} |"
        )
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Score requirement extraction on the Word test set.")
    parser.add_argument("--set", choices=SET_NAMES, default="tuning", dest="set_name")
    how = parser.add_mutually_exclusive_group()
    how.add_argument("--config", help="a rule file to score instead of the suggested draft")
    how.add_argument("--by-layout", action="store_true", help="suggest one draft per layout")
    args = parser.parse_args(argv)

    folder = WORD_SPECS / args.set_name
    documents = load_expected(args.set_name)
    if args.config:
        extracted = extract(folder, load_rule_file(args.config))
        print(f"Set `{args.set_name}`, rules from `{args.config}`\n")
    elif args.by_layout:
        patterns, extracted = suggested_by_layout(folder, documents)
        print(f"Set `{args.set_name}`, one suggested draft per layout\n")
        print("\n".join(f"- {layout}: `{pattern}`" for layout, pattern in patterns.items()), end="\n\n")
    else:
        rule_file, extracted = suggested(folder)
        print(f"Set `{args.set_name}`, one suggested draft for the whole set: `{rule_file.id_pattern}`\n")
    print(report(score(extracted, documents)))


if __name__ == "__main__":
    main()
