"""Headings and paragraphs that start with an ID (#183). Pure: a document's
body in, the lines and what is under them out, and whether each prefix is
sure enough to draft a layout for."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass

from app.pipeline.rules.engine import AFTER_ID, Line, id_at_start
from app.pipeline.rules.unread import ID_SHAPED
from app.pipeline.suggest.tables import (
    DOUBTFUL_HEADINGS,
    OTHER_HEADINGS,
    OTHER_PREFIXES,
    family,
    header_key,
)

# A prefix needs this many different IDs, this share of which appear once.
MIN_IDS = 2
MIN_ONCE_SHARE = 0.9
# This share of a prefix's texts saying shall, must or should supports it.
MIN_MODAL_SHARE = 0.8
# A prefix whose IDs tables or cards already read to this share needs no layout.
MAX_COVERED_SHARE = 0.8
# A title is at most this many words, and doesn't end a sentence.
TITLE_WORDS = 10
# Reading on is ticked when this share of the lines that say anything agree.
MIN_AGREE_SHARE = 0.8

# Words that are numbered and aren't requirements.
_CAPTIONS = frozenset(
    "ANNEX APPENDIX CHAPTER FIG FIGURE PHASE RELEASE SECTION SPRINT STEP TABLE VERSION".split()
)
# Prefixes common enough on tables, but on lines only with shall, must or should.
_NEEDS_MODAL = frozenset(["RQ"])
_MODAL = re.compile(r"\b(shall|must|should)\b", re.IGNORECASE)
# `3.2.1`: typed numbers, which change when a person renumbers.
TYPED_ID = re.compile(r"\d+(?:\.\d+){2,}")
# The doubt about a prefix that is neither familiar nor worded as a requirement.
UNFAMILIAR = "IDs aren't seen under a requirement header"
# Doubts that say the IDs are likely no requirements' (#184).
TOO_FEW = "too few to go by"
REPEATED = "appear more than once"
_SENTENCE_END = re.compile(r"[.!?。;；:：]$")


@dataclass(frozen=True)
class Entry:
    """A heading or paragraph that starts with an ID."""

    document: str
    req_id: str
    # `heading` or `paragraph`.
    kind: str
    # What follows the ID on its line, and the paragraphs below it.
    own: str
    below: tuple[str, ...]
    # The chapter that says it is no requirement, if one does.
    chapter: str

    @property
    def family(self) -> str:
        return family(self.req_id)

    @property
    def is_title(self) -> bool:
        return not self.own or (len(self.own.split()) <= TITLE_WORDS and not _SENTENCE_END.search(self.own))

    @property
    def text(self) -> str:
        """What the requirement would get: a heading takes what is below it, a
        paragraph only when its line is a title."""
        below = self.below if self.kind == "heading" or self.is_title else ()
        return "\n".join(filter(None, [self.own, *below]))


def _starts(text: str) -> tuple[str, str] | None:
    """(the ID, the rest) of a line that starts with one."""
    for id_re in (ID_SHAPED, TYPED_ID):
        found = id_at_start(id_re, text)
        if found is None:
            continue
        match, rest_of = found
        req_id = match.group(0)
        if family(req_id) in _CAPTIONS:
            return None
        after = AFTER_ID.match(rest_of, match.end())
        return req_id, rest_of[after.end() if after else match.end() :].strip()
    return None


def read_lines(document: str, blocks: Sequence[Line | object]) -> list[Entry]:
    """The entries of a document's body; anything that isn't a `Line` is a table."""
    lines = [(at, block) for at, block in enumerate(blocks) if isinstance(block, Line) and block.text.strip()]
    starts = {at: found for at, line in lines if (found := _starts(line.text.strip())) is not None}

    entries: list[Entry] = []
    chapters: list[tuple[int, str]] = []  # The headings above, by level.
    for order, (at, line) in enumerate(lines):
        if line.level is not None:
            chapters = [(level, text) for level, text in chapters if level < line.level]
        if at in starts:
            req_id, own = starts[at]
            below: list[str] = []
            for next_at, next_line in lines[order + 1 :]:
                ends = next_line.level is not None and (line.level is None or next_line.level <= line.level)
                if ends or next_at in starts:
                    break
                below.append(next_line.text.strip())
            chapter = next((text for _, text in reversed(chapters) if _other_chapter(text)), "")
            kind = "paragraph" if line.level is None else "heading"
            entries.append(Entry(document, req_id, kind, own, tuple(below), chapter))
        elif line.level is not None:
            chapters.append((line.level, " ".join(line.text.split())))
    return entries


def _other_chapter(heading: str) -> bool:
    key = header_key(heading)
    return bool(OTHER_HEADINGS.search(key) or DOUBTFUL_HEADINGS.search(key))


@dataclass(frozen=True)
class Prefix:
    """What one prefix's headings or paragraphs amount to."""

    kind: str
    name: str
    entries: tuple[Entry, ...]
    reads_on: bool = False
    # Why it is only listed, or why it is offered unticked.
    other: str = ""
    doubt: str = ""


def _reads_on(entries: Sequence[Entry]) -> tuple[bool, str]:
    """A title with text below says the text is below; a full sentence says it
    isn't; a title with nothing below says nothing."""
    yes = sum(entry.is_title and bool(entry.below) for entry in entries)
    no = sum(not entry.is_title for entry in entries)
    if not yes + no:
        return False, ""
    share = yes / (yes + no)
    reads_on = yes >= 2 and share > 0.5
    agree = share >= MIN_AGREE_SHARE if reads_on else share <= 1 - MIN_AGREE_SHARE
    return reads_on, "" if agree else "some lines are only titles with the text below, and others aren't"


def judge(entries: Sequence[Entry], familiar: set[str], covered: set[tuple[str, str]]) -> list[Prefix]:
    """Each kind's prefixes, judged apart, so that one doesn't hide another.
    `covered` are the (document, ID) pairs a ticked table or card reads."""
    grouped: dict[tuple[str, str], list[Entry]] = defaultdict(list)
    for entry in entries:
        grouped[(entry.kind, entry.family)].append(entry)

    prefixes = []
    for (kind, name), found in sorted(grouped.items()):
        aside = [e for e in found if e.chapter]
        if aside:
            prefixes.append(Prefix(kind, name, tuple(aside), other=f"under `{aside[0].chapter}`"))
        here = tuple(e for e in found if not e.chapter)
        if not here:
            continue
        ids = {(e.document, e.req_id) for e in here}
        if name in OTHER_PREFIXES:
            prefixes.append(Prefix(kind, name, here, other=f"`{name}` IDs"))
            continue
        if len(ids & covered) >= MAX_COVERED_SHARE * len(ids):
            prefixes.append(Prefix(kind, name, here, other="a table or card already reads these IDs"))
            continue

        modal = sum(bool(_MODAL.search(e.text)) for e in here) >= MIN_MODAL_SHARE * len(here)
        counts = Counter((e.document, e.req_id) for e in here)
        once = sum(count == 1 for count in counts.values()) / len(counts)
        reads_on, mixed = _reads_on(here) if kind == "paragraph" else (False, "")

        doubts = []
        if not name:
            # A version, or a chapter's number, which a heading's always is.
            if not modal or kind == "heading":
                continue
            doubts.append("typed numbers change when the document is renumbered")
        elif not (modal or (name in familiar and name not in _NEEDS_MODAL)):
            doubts.append(f"`{name}` {UNFAMILIAR}")
        if len({e.req_id for e in here}) < MIN_IDS:
            doubts.append(f"one ID is {TOO_FEW}")
        if once < MIN_ONCE_SHARE:
            doubts.append(f"its IDs {REPEATED}")
        if mixed:
            doubts.append(mixed)
        prefixes.append(Prefix(kind, name, here, reads_on, doubt="; ".join(doubts)))
    return prefixes

