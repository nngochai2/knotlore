"""The shortcut in the search for an ID at the start of a line (#222).

`leading_id` tries a pattern at every word end. Before that, one match of a
looser copy of the pattern says whether any of them can succeed. It must never
say no where the full search, kept here as the reference, finds an ID.
"""

from __future__ import annotations

import random
import re
import unicodedata
from pathlib import Path
from typing import Any

import pytest

from app.configs.templates import CONFIG_TEMPLATES
from app.pipeline.rules import engine, prefilter
from app.pipeline.rules.schema import load_rule_file, rule_file_from_dict
from app.pipeline.sources.docx import DocxSourceAdapter
from app.pipeline.suggest.docx import _pattern
from app.pipeline.types import ExtractionResult

FIXTURES = Path(__file__).parent / "fixtures"
_ID_GOES_ON = re.compile(r"(?:[.\-\u2010\u2011]\d[^\W_]*)+")


def _full_search(id_re: re.Pattern[str], text: str, cut: bool = False) -> re.Match[str] | None:
    """`leading_id` as it was before the shortcut."""
    for end in range(len(text), 0, -1):
        if end < len(text) and not (text[end].isspace() or unicodedata.category(text[end]).startswith("P")):
            continue
        if not cut and _ID_GOES_ON.match(text, end):
            continue
        match = id_re.match(text, 0, end)
        if match and match.end() == end:
            return match
    return None


def _result(match: re.Match[str] | None) -> object:
    return None if match is None else (match.span(), match.groups(), match.groupdict())


def _assert_same(id_re: re.Pattern[str], text: str) -> bool:
    found = False
    for cut in (False, True):
        expected = _result(_full_search(id_re, text, cut))
        assert _result(engine.leading_id(id_re, text, cut)) == expected, (id_re.pattern, id_re.flags, text, cut)
        found = found or expected is not None
    return found


PATTERNS = [
    r"^(?:BR|FR)[-_ ]?(\d+)$",
    r"(?:BR|FR)-\d+",
    r"^(?P<prefix>FR|BR)[-\s‐‑]*(?P<number>\d+)$",
    r"^(?:FR[-\s]*(\d{1,6})|(?:FR)[-\s]*\d+(?:[._‐‑-]\d+)*[a-z]?)$",
    r"^(FR-)?\d+(\.\d+)?$",
    r"^(?=FR)\w+-\d+$",
    r"^(?!CR)[A-Z]{2}-\d+$",
    r"^FR-\d+(?!\d)",
    r"^FR-\d+(?=:)",
    r"^FR-\d+(?=\s|$)",
    r"^FR(?=-\d)-\d+$",
    r"(?<![A-Z])FR-(?<=-)\d+\b",
    r"\bFR\b[-\s]?\d+\b",
    r"FR-\d+\B",
    r"^FR$|^BR-\d+$",
    r"FR-\d+\Z",
    r"\d*",
    r"(?:FR)?",
    r"(?:\b|F|R)*-?\d+$",
    r"(a+)-\1",
    r"(F)?(?(1)R|BR)-\d+",
    r"(?>FR|F)-?\d+",
    r"FR-?\d++$",
    r"(?!)",
    r"^(?:YÊU CẦU|Yêu cầu)\s*(\d+)$",
    r"^要件[-－]?\d+$",
    r"(?s)FR.\d+",
    r"(?x) FR - \d+ $ ",
]

PARTS = [
    "FR", "BR", "fr", "CR", "F", "R", "-", "‑", "‐", " ", "\t", "\n", "_", "1", "2", "12", ".", ",", ":",
    ";", "!", ")", "(", "（", "）", "：", "、", "。", "．", "a", "x", "• ", "* ", "- ", "– ", "Yêu cầu",
    "yêu cầu", "要件", "the desk", "FR-1", "FR-1.2", "FR-1:", "FR‑7", "shall",
]


def _lines(seed: int, count: int) -> list[str]:
    rng = random.Random(seed)
    written = [
        "FR-1", "FR-1 Login", "FR-1.2 Login", "FR-1: 2 users", "FR-1. Login", "FR-1 - Login", "• FR-2 Log out",
        "* BR-3", "- FR-4 text", "FR‑5 no-break", "FR-6： full width", "Yêu cầu 7: đăng nhập", "要件-8。", "aa-a",
    ]
    return written + ["".join(rng.choice(PARTS) for _ in range(rng.randint(0, 9))).strip() for _ in range(count)]


@pytest.mark.parametrize("flags", [0, re.IGNORECASE, re.MULTILINE], ids=["plain", "ignorecase", "multiline"])
def test_hand_written_patterns_find_what_the_full_search_finds(flags: int) -> None:
    lines = _lines(222, 400)
    found = 0
    for pattern in PATTERNS:
        id_re = re.compile(pattern, flags)
        found += sum(_assert_same(id_re, line) for line in lines)
    assert found > 200  # or the lines are no test


def test_generated_patterns_find_what_the_full_search_finds() -> None:
    rng = random.Random(49)
    atoms = [
        "FR", "-", r"[-\s]*", r"\d+", r"(\d+)", r"(?:\.\d+)*", "[a-z]?", "(FR|BR)?", ".", r"\w+", r"\s",
        "[:：]?", r"(?P<n>\d)", r"\b", r"\B", "$", "^", r"(?=\d)", r"(?!\.)", r"(?<=R)", r"(?<!-)", "|", ".*?",
        "x*", "(?:a|)", r"(?:\b|F)", r"\.", "‑", "yêu cầu", "（", r"(?:-\d+)+", r"\S+", "[^-]+", r"(?=.*:)",
    ]
    lines = _lines(49, 40)
    compiled = found = 0
    for _ in range(3000):
        pattern = "".join(rng.choice(atoms) for _ in range(rng.randint(1, 6)))
        try:
            id_re = re.compile(pattern, rng.choice([0, re.IGNORECASE, re.MULTILINE]))
        except re.error:
            continue
        compiled += 1
        found += sum(_assert_same(id_re, line) for line in lines)
    assert compiled > 1500 and found > 1000


class _Counted:
    """A compiled pattern that counts the matches tried with it."""

    def __init__(self, pattern: str, flags: int = 0) -> None:
        self._re = re.compile(pattern, flags)
        self.pattern, self.flags = self._re.pattern, self._re.flags
        self.calls = 0

    def match(self, *args: Any) -> re.Match[str] | None:
        self.calls += 1
        return self._re.match(*args)


PROSE = "The desk records each arrival. " * 40


def _suggested(*ids: str) -> str:
    return _pattern(ids, 2).pattern


QUALIFY = [
    _suggested("BR-1", "BR-22"),
    _suggested("BR-1", "FR-2"),
    _suggested("FR-APP-1", "FR-APP-2"),
    _suggested("BR-1", "FR-15.1"),
    CONFIG_TEMPLATES["docx"]["id_pattern"],
    load_rule_file(str(FIXTURES / "br_requirements.yml")).id_pattern,
    r"^(?!CR)(?P<prefix>FR|BR)-(?P<number>\d+)(?![.\d])$",
    r"\bFR-\d+\b",
    r"FR(?:-[A-Z]+)+-\d+(?:[.\-]\d+)*[a-z]?",
]


@pytest.mark.parametrize("pattern", QUALIFY)
def test_prose_is_ruled_out_without_trying_word_ends(pattern: str) -> None:
    id_re = _Counted(pattern, re.IGNORECASE)
    assert engine.leading_id(id_re, PROSE) is None  # type: ignore[arg-type]
    assert id_re.calls == 0


@pytest.mark.parametrize(
    "pattern",
    [
        r"(a)-\1",
        r"(F)?(?(1)R|BR)",
        r"(?>FR|F)-\d+",
        r"FR-\d++",
        r"(?:F?)+R",
        # A lookaround that may guard a slow part, which the check would lose.
        r"(?=[^!]*!)(?:\w+\s?)+!",
        r"(?:\w+\b)+!",
    ],
)
def test_patterns_that_get_the_full_search(pattern: str) -> None:
    assert prefilter._looser(re.compile(pattern)) is None


def test_anything_unexpected_means_the_full_search(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(*args: object) -> object:
        raise AttributeError("a private part of re changed")

    monkeypatch.setattr(prefilter, "_parse", broken)
    prefilter._looser.cache_clear()
    try:
        id_re = re.compile(r"^FR-\d+$")
        assert prefilter._looser(id_re) is None
        match = engine.leading_id(id_re, "FR-1 Log in")
        assert match is not None and match.group(0) == "FR-1"
    finally:
        prefilter._looser.cache_clear()


def _read_folder(folder: Path, raw: dict[str, Any]) -> list[ExtractionResult]:
    adapter = DocxSourceAdapter(rule_file_from_dict(raw))
    return [adapter.extract(adapter.load(doc), None) for doc in adapter.discover(str(folder))]


LAYOUTS: list[dict[str, Any]] = [
    {"id": "ly-table", "name": "Tables", "kind": "table", "id_headers": ["ID", "Ref"]},
    {"id": "ly-cards", "name": "Cards", "kind": "card", "id_labels": ["ID"], "text_labels": ["Description"]},
    {"id": "ly-heads", "name": "Headings", "kind": "heading"},
    {"id": "ly-lines", "name": "Lines", "kind": "paragraph"},
]


@pytest.mark.parametrize("folder", ["docs", "word_specs/tuning"])
@pytest.mark.parametrize("pattern", [r"^(?:[A-Z]{1,5})[-_ ]?\d+$", r"^(?!CR)[A-Z]{2,4}-?\d+\b", r"^[A-Z]+-\d+"])
def test_the_documents_in_the_repo_read_the_same(folder: str, pattern: str, monkeypatch: pytest.MonkeyPatch) -> None:
    raw = {"name": "Invented", "node_label": "REQUIREMENT", "id_pattern": pattern, "layouts": LAYOUTS}
    with_shortcut = _read_folder(FIXTURES / folder, raw)
    monkeypatch.setattr(engine, "may_start", lambda id_re, text: True)
    assert with_shortcut == _read_folder(FIXTURES / folder, raw)
