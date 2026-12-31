"""What a folder preview gives the review screen (#184): for each layout its
requirements, documents and examples, and the IDs that look missed. It is
worked out from the dry run's results, so the counts are what a run writes."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from statistics import median

from app.api._models import ResponseModel
from app.pipeline.excerpts import clip, in_turn, word_count
from app.pipeline.rules.engine import ROW_MATCH_RULE_ID
from app.pipeline.types import ExtractionResult, UnreadId

EXAMPLES = 30
LONG_EXAMPLES = 5
MISSED = 200
# A requirement is very long at this many words and this many times its
# layout's median: a layout that reads on takes everything below into the last
# one before a chapter it can't see.
LONG_WORDS = 150
LONG_TIMES_MEDIAN = 4


class ExampleOut(ResponseModel):
    """A requirement as read."""

    id: str
    # Its start, if it is long.
    text: str
    words: int
    document: str
    # Much longer than the rest of its layout's.
    long: bool


class LayoutSummaryOut(ResponseModel):
    """What one layout read in the folder. A layout that read nothing has no
    entry; a config without layouts has one, `id-pattern-match`."""

    id: str
    requirement_count: int
    document_count: int
    # From each document in turn.
    examples: list[ExampleOut]
    # The very long ones, longest first.
    long_count: int
    long: list[ExampleOut]


class MissedOut(ResponseModel):
    """An ID that wasn't read."""

    id: str
    # What stands beside it, or "".
    text: str
    words: int
    document: str
    # The table's number from 1, or null for a paragraph or heading.
    table: int | None
    heading: str
    column: str | None


class MissedListOut(ResponseModel):
    # One for each ID of each document; `items` holds the first of them.
    total: int = 0
    items: list[MissedOut] = []


def layout_summaries(
    results: Mapping[str, ExtractionResult], documents: Mapping[str, str], layout_ids: Iterable[str]
) -> list[LayoutSummaryOut]:
    """`documents` maps a document's id to what it is called; `layout_ids` are
    the config's, in its order."""
    wanted = list(layout_ids) or [ROW_MATCH_RULE_ID]
    # By layout, then by document: (ID, text).
    read: dict[str, dict[str, list[tuple[str, str]]]] = {layout: {} for layout in wanted}
    # A node two documents write counts once, as in the graph.
    seen: set[str] = set()
    for doc_id in sorted(results, key=lambda d: documents.get(d, d)):
        for entity in results[doc_id].entities:
            if entity.rule_id in read and "req_id" in entity.properties and entity.id not in seen:
                seen.add(entity.id)
                of_document = read[entity.rule_id].setdefault(documents.get(doc_id, doc_id), [])
                of_document.append((str(entity.properties["req_id"]), str(entity.properties.get("body") or "")))

    summaries: list[LayoutSummaryOut] = []
    for layout, by_document in read.items():
        everything = [
            (req_id, text, word_count(text), document)
            for document, found in by_document.items()
            for req_id, text in found
        ]
        if not everything:
            continue
        limit = max(LONG_WORDS, LONG_TIMES_MEDIAN * median(words for _, _, words, _ in everything))

        def example(found: tuple[str, str, int, str]) -> ExampleOut:
            req_id, text, words, document = found
            return ExampleOut(id=req_id, text=clip(text), words=words, document=document, long=words >= limit)

        per_document = [[found for found in everything if found[3] == document] for document in by_document]
        long = sorted((found for found in everything if found[2] >= limit), key=lambda f: -f[2])
        summaries.append(
            LayoutSummaryOut(
                id=layout,
                requirement_count=len(everything),
                document_count=len(by_document),
                examples=[example(found) for found in in_turn(per_document, EXAMPLES)],
                long_count=len(long),
                long=[example(found) for found in long[:LONG_EXAMPLES]],
            )
        )
    return summaries


def missed_lists(
    results: Mapping[str, ExtractionResult], documents: Mapping[str, str]
) -> tuple[MissedListOut, MissedListOut]:
    """(IDs a pattern matches, IDs in another form), one for each ID of each
    document: in the first of its places that has a text beside it."""
    found: dict[str, list[tuple[str, UnreadId]]] = {"not_read": [], "other_form": []}
    for doc_id in sorted(results, key=lambda d: documents.get(d, d)):
        kept: dict[str, UnreadId] = {}
        for record in results[doc_id].unread_ids:
            if record.req_id not in kept or (record.text and not kept[record.req_id].text):
                kept[record.req_id] = record
        for record in kept.values():
            found[record.reason].append((documents.get(doc_id, doc_id), record))

    def listed(records: list[tuple[str, UnreadId]]) -> MissedListOut:
        return MissedListOut(
            total=len(records),
            items=[
                MissedOut(
                    id=r.req_id,
                    text=clip(r.text),
                    words=word_count(r.text),
                    document=document,
                    table=r.table,
                    heading=r.heading,
                    column=r.column,
                )
                for document, r in records[:MISSED]
            ],
        )

    return listed(found["not_read"]), listed(found["other_form"])
