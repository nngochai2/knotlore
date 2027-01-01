"""Correct a Word draft by example (#184):

    POST /configs/correct/table  {source_path, data, document, table | req_id} -> one table's cells
    POST /configs/correct        {source_path, data, document, table, picks}   -> the changed rules
                                                                                  and what they change
    POST /configs/id-pattern     {data, layout_id, examples}                  -> ID settings for those IDs
    POST /configs/id-pattern/check {data, layout_id, pattern}                 -> a hand-typed one is usable

Both only read. `data` is the unsaved draft being reviewed; the changed rules
come back for the user to accept, and saving is still `POST /configs`."""

from __future__ import annotations

import asyncio
import re
import threading
from collections.abc import Callable, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

from docx import Document as DocxDocument
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.api._models import ResponseModel
from app.api._schema_errors import from_validation_error
from app.api.preview import discover_folder
from app.configs.store import ConfigSchemaValidationError, check_new
from app.pipeline.excerpts import clip
from app.pipeline.registry import CONFIG_FROM_DICT, SOURCES
from app.pipeline.rules.engine import Line
from app.pipeline.sources.docx import body_blocks
from app.pipeline.suggest.correct import (
    Changes,
    Document,
    OtherPrefix,
    Pick,
    Read,
    Refused,
    add_layout,
    changes,
    check_pattern,
    columns_of,
    correct,
    engine_of,
    guess,
    id_pattern_from,
    marked,
)
from app.runtime import DockerRuntime

# Rows of a table sent for picking: its first few, and those around the one asked about.
_TOP_ROWS, _AROUND, _ROWS = 3, 4, 12
_EXAMPLES = 5
_CACHED = 1000


class CellOut(ResponseModel):
    # The first grid column it covers, which a pick names, and how many it covers.
    column: int
    span: int
    text: str


class RowOut(ResponseModel):
    # Its number in the table, from 0.
    row: int
    cells: list[CellOut]


class PickOut(ResponseModel):
    row: int
    column: int


class TableOut(ResponseModel):
    document: str
    # Its number among the document's tables, from 1.
    table: int
    heading: str
    rows: list[RowOut]
    row_count: int
    # Documents in the folder, all of which a change is counted over.
    document_count: int
    # The layout that reads it, its kind and the cells it takes; null if none does.
    layout_id: str | None = None
    kind: str | None = None
    id_cell: PickOut | None = None
    text_cell: PickOut | None = None
    # Guessed cells of the row asked about, where the rules don't read it.
    id_guess: PickOut | None = None
    text_guess: PickOut | None = None


class ReadOut(ResponseModel):
    document: str
    id: str
    text: str


class ChangedOut(ResponseModel):
    before: ReadOut
    after: ReadOut


class ChangesOut(ResponseModel):
    """What a run would write differently. The lists hold the first few."""

    gained_count: int
    lost_count: int
    changed_count: int
    # Documents with any of those.
    documents: int
    total: int
    gained: list[ReadOut]
    lost: list[ReadOut]
    changed: list[ChangedOut]


class OtherPrefixOut(ResponseModel):
    prefix: str
    count: int
    example: str
    included: bool


class CorrectionOut(ResponseModel):
    # The whole config with the change; nothing is saved.
    data: dict[str, Any]
    layout_id: str
    # True for a new layout made beside the one that reads the table.
    separate: bool
    # The first few requirements the changed rules read in the picked table.
    reads: list[ReadOut]
    changes: ChangesOut
    other_prefixes: list[OtherPrefixOut] = []


class CellPick(BaseModel):
    row: int
    column: int


class TableRequest(BaseModel):
    source_path: str
    data: dict[str, Any]
    document: str
    # Which table of the document, from 1; or the one that reads `req_id`.
    table: int | None = None
    req_id: str | None = None


class CorrectRequest(BaseModel):
    source_path: str
    data: dict[str, Any]
    document: str
    table: int
    # Either may be left out to keep where it is read from now; a table nothing
    # reads needs both.
    id_cell: CellPick | None = None
    text_cell: CellPick | None = None
    # For a new layout: other prefixes to read as well.
    prefixes: list[str] = []


class IdPatternRequest(BaseModel):
    data: dict[str, Any]
    layout_id: str
    examples: list[str]


class PatternCheckRequest(BaseModel):
    data: dict[str, Any]
    layout_id: str
    pattern: str


class PatternCheckOut(ResponseModel):
    ok: bool = True


class WrittenOut(ResponseModel):
    example: str
    # As a run writes it now; null if the layout doesn't read it.
    before: str | None
    after: str


class IdPatternOut(ResponseModel):
    id_pattern: str
    id_format: str
    id_flags: str
    examples: list[WrittenOut]


def _refused(message: str) -> HTTPException:
    return HTTPException(422, {"error_code": "pick_refused", "message": message})


def _read_out(read: Read) -> ReadOut:
    return ReadOut(document=read.document, id=read.req_id, text=clip(read.text))


def _changes_out(found: Changes) -> ChangesOut:
    touched = {r.document for r in (*found.gained, *found.lost, *(after for _, after in found.changed))}
    return ChangesOut(
        gained_count=len(found.gained),
        lost_count=len(found.lost),
        changed_count=len(found.changed),
        documents=len(touched),
        total=found.total,
        gained=[_read_out(r) for r in found.gained[:_EXAMPLES]],
        lost=[_read_out(r) for r in found.lost[:_EXAMPLES]],
        changed=[ChangedOut(before=_read_out(a), after=_read_out(b)) for a, b in found.changed[:_EXAMPLES]],
    )


def create_correct_router(docker: DockerRuntime | None = None, hide: Callable[[str], str] = str) -> APIRouter:
    router = APIRouter(prefix="/configs", tags=["configs"])
    # Parsed documents by file, size and time written: parsing is most of the
    # time a change takes to show, and picks come one after another.
    cache: dict[tuple[str, int, int], Document] = {}
    lock = threading.Lock()

    def load(name: str, path: str) -> Document | None:
        stat = Path(path).stat()
        key = (str(path), stat.st_size, stat.st_mtime_ns)
        found = cache.get(key)
        if found is None:
            try:
                blocks = body_blocks(DocxDocument(path))
            except Exception:  # noqa: BLE001 - a run reports a broken file; here it has nothing to say
                return None
            found = Document(name, tuple(blocks))
            with lock:
                if len(cache) >= _CACHED:
                    cache.pop(next(iter(cache)))
                cache[key] = found
        return replace(found, name=name)

    def validated(data: dict[str, Any]) -> None:
        try:
            check_new("docx", data)
        except ConfigSchemaValidationError as exc:
            raise from_validation_error(exc) from exc

    def documents_of(source_path: str, data: dict[str, Any]) -> tuple[dict[str, str], list[str]]:
        adapter = SOURCES["docx"][0](CONFIG_FROM_DICT["docx"](data))
        by_name, names = discover_folder(adapter, source_path, docker, hide)
        return {name: by_name[name].path for name in names}, names

    def one(paths: dict[str, str], name: str) -> Document:
        if name not in paths:
            raise HTTPException(404, f"Document {name!r} not found")
        found = load(name, paths[name])
        if found is None:
            raise _refused(f"'{name}' couldn't be read as a Word document.")
        return found

    def table_of(document: Document, number: int) -> tuple[str, Sequence[Any]]:
        tables = document.tables
        if not 1 <= number <= len(tables):
            raise HTTPException(404, f"'{document.name}' has no table {number}")
        return tables[number - 1]

    def number_with(document: Document, data: dict[str, Any], req_id: str) -> int:
        engine = engine_of(data)
        for number, (_, rows) in enumerate(document.tables, start=1):
            if any(r.req_id == req_id for r in engine.requirements_in(rows) or ()):
                return number
        raise _refused(f"{req_id} isn't read from a table in '{document.name}'.")

    def show(payload: TableRequest) -> TableOut:
        paths, names = documents_of(payload.source_path, payload.data)
        document = one(paths, payload.document)
        if payload.table is None and payload.req_id is None:
            raise HTTPException(422, "Give a table or a req_id")
        number = payload.table or number_with(document, payload.data, payload.req_id or "")
        heading, rows = table_of(document, number)
        now = marked(payload.data, rows, payload.req_id)
        read = {r.req_id for r in engine_of(payload.data).requirements_in(rows) or ()}
        guesses = (None, None) if payload.req_id in read else guess(rows, payload.req_id)
        # The row asked about, else the one the layout reads first.
        start = guesses[0] or now.id
        at = start.row if start else 0
        shown = sorted(
            {*range(min(_TOP_ROWS, len(rows))), *range(max(0, at - _AROUND), min(len(rows), at - _AROUND + _ROWS))}
        )
        layout = next((x for x in payload.data.get("layouts", []) if x["id"] == now.layout_id), None)
        return TableOut(
            document=document.name,
            table=number,
            heading=heading,
            rows=[
                RowOut(
                    row=i,
                    cells=[
                        CellOut(column=column, span=span, text=clip(rows[i].cells[index]))
                        for column, span, index in columns_of(rows[i])
                    ],
                )
                for i in shown
            ],
            row_count=len(rows),
            document_count=len(names),
            layout_id=now.layout_id,
            kind=None if layout is None else layout["kind"],
            id_cell=None if now.id is None else PickOut(row=now.id.row, column=now.id.column),
            text_cell=None if now.text is None else PickOut(row=now.text.row, column=now.text.column),
            id_guess=None if guesses[0] is None else PickOut(row=guesses[0].row, column=guesses[0].column),
            text_guess=None if guesses[1] is None else PickOut(row=guesses[1].row, column=guesses[1].column),
        )

    def change(payload: CorrectRequest) -> CorrectionOut:
        paths, names = documents_of(payload.source_path, payload.data)
        picked = one(paths, payload.document)
        _, rows = table_of(picked, payload.table)
        documents = [d for d in (load(name, paths[name]) for name in names) if d is not None]
        for cell in (payload.id_cell, payload.text_cell):
            if cell is not None and not 0 <= cell.row < len(rows):
                raise _refused("That table has no such row.")
        id_pick, text_pick = (
            None if cell is None else Pick(cell.row, cell.column) for cell in (payload.id_cell, payload.text_cell)
        )
        others: list[OtherPrefix] = []
        try:
            if marked(payload.data, rows).layout_id is None:
                if id_pick is None or text_pick is None:
                    raise Refused("Pick the cell with the ID and the cell with the text.")
                result, others = add_layout(payload.data, documents, rows, id_pick, text_pick, payload.prefixes)
            else:
                result = correct(payload.data, documents, rows, id_pick, text_pick)
        except Refused as exc:
            raise _refused(str(exc)) from exc
        validated(result.data)
        read = engine_of(result.data).requirements_in(rows) or ()
        return CorrectionOut(
            data=result.data,
            layout_id=result.layout_id,
            separate=result.separate,
            reads=[ReadOut(document=picked.name, id=r.req_id, text=clip(r.body)) for r in read[:_EXAMPLES]],
            changes=_changes_out(changes(payload.data, result.data, documents)),
            other_prefixes=[
                OtherPrefixOut(prefix=o.prefix, count=o.count, example=o.example, included=o.included) for o in others
            ],
        )

    @router.post("/correct/table", response_model=TableOut)
    async def table_to_pick_from(payload: TableRequest) -> TableOut:
        """One table's cells, and where the rules read from in it."""
        validated(payload.data)
        return await asyncio.to_thread(show, payload)

    @router.post("/correct", response_model=CorrectionOut)
    async def correct_by_example(payload: CorrectRequest) -> CorrectionOut:
        """The rules changed to take the picked cells, and what that changes in
        the folder. Nothing is written."""
        validated(payload.data)
        return await asyncio.to_thread(change, payload)

    @router.post("/id-pattern", response_model=IdPatternOut)
    async def id_pattern(payload: IdPatternRequest) -> IdPatternOut:
        """ID settings for a layout from example IDs. Reads nothing."""
        validated(payload.data)
        try:
            found = id_pattern_from(payload.data, payload.layout_id, payload.examples)
        except Refused as exc:
            raise _refused(str(exc)) from exc
        except re.error as exc:
            raise _refused(f"A pattern in these rules can't be read: {exc.msg}.") from exc
        return IdPatternOut(
            id_pattern=found.id_pattern,
            id_format=found.id_format,
            id_flags=found.id_flags,
            examples=[WrittenOut(example=w.example, before=w.before, after=w.after) for w in found.examples],
        )

    @router.post("/id-pattern/check", response_model=PatternCheckOut)
    async def check_id_pattern(payload: PatternCheckRequest) -> PatternCheckOut:
        """Whether a run could use a hand-typed pattern. Reads nothing."""
        validated(payload.data)
        try:
            check_pattern(payload.data, payload.layout_id, payload.pattern)
        except Refused as exc:
            raise _refused(str(exc)) from exc
        return PatternCheckOut()

    return router
