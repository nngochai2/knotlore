"""The preview endpoint (spec §4.1 design test, §7, §8; ticket #9):

    POST /configs/{id}/preview   {sample: fixture_id | uploaded file | source_path [+ document], data?}
                                 -> ExtractionResult
    POST /configs/preview        {source_type, data, source_path [+ document]} -> ExtractionResult
    GET  /configs/{id}/samples   -> the fixture ids a preview of that config accepts

`data`, when sent, is the Rules page's unsaved edit of the config (a JSON
object, #11). It's validated as `PUT /configs/{id}` would validate it, and
previewed instead of the saved config; nothing is written.

Loads the requested config via `ConfigsStore` (the same store the Configs
API sits on), builds the same `SourceAdapter` a real job would (`SOURCES`),
and runs it through the exact same `Pipeline.run` the Jobs API's runner
uses -- the only difference is the sink: a `DryRunSink` that collects
instead of writing to Neo4j/ChromaDB. If preview ever needed a separate
extraction path, the `Pipeline.run` abstraction would have failed its
design test (`pipeline/core.py`); it doesn't, so this module is nothing
more than "resolve a directory + a target doc, then call Pipeline.run".
An Azure DevOps work item is previewed together with the changeset documents
it links: ingestion writes its commits, and their links, from those.

A "sample" is either a named fixture (`fixture_id`, a path relative to
`fixtures_dir/{docs,vault}` matching what that source type's adapter would
discover) or a one-off uploaded file, sent as `multipart/form-data` since
the two are mutually exclusive alternatives for the same logical field
rather than two endpoints. A fixture is resolved against its *entire*
source root (not an isolated copy of just that one file) so cross-document
structure a real job would see -- an Obsidian note's wikilinks to its
vault siblings, for instance -- resolves identically in preview and in a
real job over the same `source_path` (the acceptance criterion this ticket
asks a test to assert). An upload has no such siblings to resolve against,
so it's dropped into a throwaway directory of its own.

A `source_path` previews against the user's own folder (#152): the Ingest
wizard's step 3 shows what the config would extract from the folder just
entered. It discovers the documents there with the config's adapter, like a
fixture root, and previews `document` (a path relative to the folder) or the
first one. The result carries a `folder` summary: every document found, and
entity counts by type across all of them. It writes nothing either, and a
folder that is missing, empty or unreadable gets the messages a run gives,
with the same Docker hints (#122, #139), as a 422 whose detail is
`{error_code, message}`. Folder sources only: an Azure DevOps project is
previewed against the sample project's work items.

`POST /configs/preview` is the same folder preview for a config that isn't
saved yet: a suggested draft (#153), validated as `POST /configs` would
validate it. It has no id, so it names its `source_type`.
"""

from __future__ import annotations

import asyncio
import json
from collections import Counter
from dataclasses import dataclass, replace
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, Callable

from fastapi import APIRouter, File, Form, HTTPException, UploadFile

from app.api._models import ResponseModel
from app.api._review import LayoutSummaryOut, MissedListOut, layout_summaries, missed_lists
from app.api._schema_errors import from_validation_error, schema_errors
from app.configs.store import (
    ConfigDetail,
    check_new,
    ConfigNotFoundError,
    ConfigSchemaValidationError,
    ConfigsStore,
)
from app.pipeline.core import Pipeline
from app.pipeline.registry import CONFIG_FROM_DICT, FOLDER_SOURCES, SOURCES
from app.pipeline.sinks.dryrun import DryRunSink
from app.pipeline.sources.azure_devops.adapter import (
    AzureDevOpsSourceAdapter,
    fixture_source_path,
)
from app.pipeline.sources.base import SourceNotFoundError, SourceUnavailableError
from app.pipeline.sources.docx import DocxSourceAdapter, Parsed
from app.pipeline.sources.files import NOTHING_REMOVED
from app.pipeline.sources.kept import KeptReadings
from app.pipeline.sources.obsidian import default_include_subfolder
from app.pipeline.types import ExtractionResult, SourceDoc
from app.runtime import DockerRuntime

# Where each source type's discoverable fixture samples live, relative to
# `fixtures_dir` -- the same fixture set `backend/tests/fixtures` already
# uses for the golden-parity gate (spec §11), reused here as the product's
# sample set too (spec §7: "user picks a fixture or uploads a sample doc").
_FIXTURE_SUBDIR_BY_SOURCE_TYPE: dict[str, str] = {
    "docx": "docs",
    "obsidian": "vault",
    # The synthetic Azure DevOps project, served by its fixture transport
    # (ADR-0037); a sample is one of its work item IDs.
    "azure_devops": "azure_devops",
}

# The extension `discover()` globs for per source type (docx.py's
# `rglob("*.docx")`, obsidian.py's `rglob("*.md")`) -- an upload gets this
# extension appended if its filename lacks it, so it's actually
# discoverable in its own throwaway directory.
_UPLOAD_EXTENSION_BY_SOURCE_TYPE: dict[str, str] = {
    "docx": ".docx",
    "obsidian": ".md",
}


class EntityOut(ResponseModel):
    id: str
    type: str
    name: str
    origin: str
    rule_id: str | None = None
    properties: dict[str, Any] = {}


class RelationshipOut(ResponseModel):
    from_id: str
    to_id: str
    type: str
    origin: str
    rule_id: str | None = None
    properties: dict[str, Any] = {}
    # The endpoints' names, so one outside the previewed document can still
    # be labelled; null if nothing in the source produced that node.
    from_name: str | None = None
    to_name: str | None = None


class UnreadTableOut(ResponseModel):
    """A table nothing read that has a column of what look like IDs (ADR-0049)."""

    # Its number among the document's tables, from 1.
    position: int
    # The heading above it, or "".
    heading: str
    # `column "Ref"`, or `column 2` where it has no header.
    column: str
    # The first few of the column's IDs, and how many it has.
    ids: list[str]
    id_count: int
    # The cells of its first row.
    headers: list[str] = []


class DocumentToCheckOut(ResponseModel):
    """A document of a previewed folder with something to look at."""

    document: str
    warnings: list[str]
    unread_tables: list[UnreadTableOut]


class FolderSummaryOut(ResponseModel):
    """A preview against a `source_path` (#152): what the config reads there."""

    # Every document the config reads in the folder, relative to it, sorted.
    documents: list[str]
    # The one previewed: the `document` asked for, or the first.
    document: str
    # Entities by type across every document in the folder.
    entity_counts: dict[str, int]
    # The documents with warnings or tables nothing read, sorted.
    documents_to_check: list[DocumentToCheckOut] = []
    # What each layout read across the folder, in the config's order.
    layouts: list[LayoutSummaryOut] = []
    # IDs that weren't read: those a pattern matches, and those it doesn't.
    missed: MissedListOut = MissedListOut()
    other_form: MissedListOut = MissedListOut()


class ExtractionResultOut(ResponseModel):
    doc_id: str
    content_hash: str
    entities: list[EntityOut]
    relationships: list[RelationshipOut]
    # What a run would say about the document.
    warnings: list[str] = []
    unread_tables: list[UnreadTableOut] = []
    # Only for a preview against a `source_path`; null otherwise.
    folder: FolderSummaryOut | None = None


class SamplesOut(ResponseModel):
    source_type: str
    fixtures: list[str]
    accepts_upload: bool


def _warnings(result: ExtractionResult) -> list[str]:
    return [warning for warning in (result.document_warning, result.warning) if warning]


def _unread_tables(result: ExtractionResult) -> list[UnreadTableOut]:
    return [
        UnreadTableOut(
            position=t.position, heading=t.heading, column=t.column, ids=list(t.ids), id_count=t.id_count,
            headers=list(t.headers),
        )
        for t in result.unread_tables
    ]


def _to_extraction_result_out(
    result: ExtractionResult, names: dict[str, str]
) -> ExtractionResultOut:
    """`names` maps node id to entity name, over everything the run produced."""
    return ExtractionResultOut(
        doc_id=result.doc_id,
        content_hash=result.content_hash,
        entities=[
            EntityOut(
                id=e.id, type=e.type, name=e.name, origin=e.origin,
                rule_id=e.rule_id, properties=dict(e.properties),
            )
            for e in result.entities
        ],
        relationships=[
            RelationshipOut(
                from_id=r.from_id, to_id=r.to_id, type=r.type, origin=r.origin,
                rule_id=r.rule_id, properties=dict(r.properties),
                from_name=names.get(r.from_id), to_name=names.get(r.to_id),
            )
            for r in result.relationships
        ],
        warnings=_warnings(result),
        unread_tables=_unread_tables(result),
    )


def _relative_posix(path: str, root: Path) -> str:
    return Path(path).resolve().relative_to(root.resolve()).as_posix()


def _folder_error(code: str, message: str) -> HTTPException:
    return HTTPException(422, {"error_code": code, "message": message})


def discover_folder(
    adapter: Any, source_path: str, docker: DockerRuntime | None, hide: Callable[[str], str] = str
) -> tuple[dict[str, SourceDoc], list[str]]:
    """The folder's documents by the name a preview gives them, and the names in
    order; a folder a run couldn't read raises what a run says about it."""
    root = Path(source_path)
    try:
        found = adapter.discover(source_path)
    except SourceNotFoundError as exc:
        hint = f" {docker.missing_folder_hint()}" if docker is not None else ""
        message = str(exc).removesuffix(NOTHING_REMOVED)
        raise _folder_error("source_not_found", hide(message) if hide(message) != message else message + hint) from exc
    except SourceUnavailableError as exc:
        raise _folder_error("source_unavailable", hide(str(exc).removesuffix(NOTHING_REMOVED))) from exc
    if not found:
        hint = f" {docker.empty_folder_hint()}" if docker is not None else ""
        message = f"Found no documents in '{source_path}' that this config reads."
        # Advice about mounts is no use for uploaded files.
        raise _folder_error("empty_source", hide(message) if hide(message) != message else message + hint)

    if getattr(adapter, "names_documents_by_label", False):
        by_name = {doc.label: doc for doc in found}
        return by_name, list(by_name)  # in the adapter's order, newest first
    by_name = {_relative_posix(doc.path, root): doc for doc in found}
    return by_name, sorted(by_name)


def _fixture_source_path(source_type: str, root: Path) -> str:
    """What a fixture run passes as `source_path`: the directory itself for
    file-based sources, the fixture-transport form for Azure DevOps."""
    return fixture_source_path(root) if source_type == "azure_devops" else str(root)


def _fixture_id_of(source_type: str, doc: SourceDoc, root: Path) -> str | None:
    """A discovered doc's fixture id: its path relative to the fixture root,
    or for Azure DevOps its work item ID. Changesets have none: they're
    pulled in through the work items that link them."""
    if source_type == "azure_devops":
        _, marker, work_item_id = doc.doc_id.rpartition(":wi:")
        return work_item_id if marker else None
    return _relative_posix(doc.path, root)


@dataclass(frozen=True)
class _FixtureCatalog:
    """The samples one config can preview, by fixture id, and the
    `source_path` that runs its adapter over them."""

    source_path: str
    docs: dict[str, SourceDoc]
    ids: list[str]


def _discover_fixtures(source_type: str, adapter: Any, fixtures_dir: str) -> _FixtureCatalog | None:
    """What the config's adapter discovers in its source type's fixture
    directory, so the samples honour the config's own filters (an Obsidian
    config's `include_folders`, for one). `None` when the source type has
    no fixture directory."""
    subdir = _FIXTURE_SUBDIR_BY_SOURCE_TYPE.get(source_type)
    root = Path(fixtures_dir) / subdir if subdir else None
    if root is None or not root.is_dir():
        return None
    source_path = _fixture_source_path(source_type, root)
    docs: dict[str, SourceDoc] = {}
    for doc in adapter.discover(source_path):
        fixture_id = _fixture_id_of(source_type, doc, root)
        if fixture_id is not None:
            docs[fixture_id] = doc
    # Work item IDs sort numerically ("9" before "10"); paths alphabetically.
    ids = sorted(docs, key=int) if source_type == "azure_devops" else sorted(docs)
    return _FixtureCatalog(source_path=source_path, docs=docs, ids=ids)


def _parse_unsaved_data(data: str) -> dict[str, Any]:
    try:
        parsed = json.loads(data)
    except json.JSONDecodeError as exc:
        raise schema_errors(("", f"data is not valid JSON: {exc}")) from exc
    if not isinstance(parsed, dict):
        raise schema_errors(("", "data must be a JSON object (the whole config)"))
    return parsed


def _run_dryrun_for_doc(
    adapter: Any,
    source_root: str,
    config: Any,
    target_doc_id: str,
    names: dict[str, str],
    counts: Counter[str] | None = None,
    to_check: list[DocumentToCheckOut] | None = None,
    every: dict[str, ExtractionResult] | None = None,
    listed: list[SourceDoc] | None = None,
) -> ExtractionResult:
    """Run `Pipeline.run` (no `store`, so a full extraction pass -- the same
    shape `cli.py` uses without `--db`) with a `DryRunSink` as the only
    sink, then pull out the doc the caller actually wants, along with any
    document that doc's preview covers. `listed` is what `discover` already
    found, if it was asked, so the folder isn't listed and hashed twice."""
    sink = DryRunSink()
    job_result = Pipeline().run(
        source=adapter,
        source_path=source_root,
        sinks=[sink],
        config=config,
        progress=lambda doc_id, fraction: None,
        discover_guard=None if listed is None else lambda discover: listed,
    )
    # The run covered every document in the source, so the names of nodes
    # the target only links to are here too.
    names.update({e.id: e.name for result in sink.results.values() for e in result.entities})
    if every is not None:
        every.update(sink.results)
    if counts is not None:
        # By node, as the graph would hold them: one written by two documents counts once.
        types = {e.id: e.type for result in sink.results.values() for e in result.entities}
        counts.update(types.values())
    if to_check is not None:
        labels = {s.doc_id: s.label for s in job_result.doc_statuses}
        to_check.extend(
            sorted(
                (
                    DocumentToCheckOut(
                        document=labels.get(doc_id) or doc_id,
                        warnings=_warnings(result),
                        unread_tables=_unread_tables(result),
                    )
                    for doc_id, result in sink.results.items()
                    if _warnings(result) or result.unread_tables
                ),
                key=lambda d: d.document,
            )
        )
    doc_ids = [target_doc_id]
    if isinstance(adapter, AzureDevOpsSourceAdapter):
        doc_ids += adapter.linked_doc_ids(target_doc_id)

    errors = {s.doc_id: s.error for s in job_result.doc_statuses}
    for doc_id in doc_ids:
        if doc_id not in sink.results:
            error = errors.get(doc_id) or "extraction produced no result"
            subject = "" if doc_id == target_doc_id else f" for linked document {doc_id}"
            raise HTTPException(422, f"Preview extraction failed{subject}: {error}")

    results = [sink.results[doc_id] for doc_id in doc_ids]
    return results[0] if len(results) == 1 else _merge_results(results)


def _merge_results(results: list[ExtractionResult]) -> ExtractionResult:
    """Several documents' results as one, under the first one's identity. A
    node or edge more than one of them writes appears once, as the sink's
    MERGE would leave it."""
    entities = {e.id: e for result in results for e in result.entities}
    relationships = {
        (r.from_id, r.type, r.to_id): r for result in results for r in result.relationships
    }
    return replace(
        results[0],
        entities=tuple(entities.values()),
        relationships=tuple(relationships.values()),
    )


def _place_upload(tmp_dir: Path, source_type: str, config: Any, filename: str, content: bytes) -> None:
    """Write an uploaded sample into its own throwaway directory so it's
    discoverable by that source type's adapter. Obsidian's `discover()`
    only picks up notes under a configured folder (spec ADR-0004), so the
    upload is nested under the config's first `include_folders` entry (or
    `main_folder` if none) to satisfy that filter the same way a real note
    living in the vault would."""
    ext = _UPLOAD_EXTENSION_BY_SOURCE_TYPE[source_type]
    name = Path(filename).name or "sample"
    if not name.endswith(ext):
        name = f"{name}{ext}"

    subdir = default_include_subfolder(config) if source_type == "obsidian" else ""

    target_dir = tmp_dir / subdir if subdir else tmp_dir
    target_dir.mkdir(parents=True, exist_ok=True)
    (target_dir / name).write_bytes(content)


def create_preview_router(
    store: ConfigsStore,
    fixtures_dir: str,
    sources: dict[str, tuple[type, Callable[[str], Any]]] = SOURCES,
    config_from_dict: dict[str, Callable[[dict[str, Any]], Any]] = CONFIG_FROM_DICT,
    docker: DockerRuntime | None = None,
    hide: Callable[[str], str] = str,
    kept: KeptReadings[Parsed] | None = None,
    used: Callable[[str], None] = lambda path: None,
) -> APIRouter:
    """`sources`/`config_from_dict` default to the real registries but are
    injectable, the same seam `create_jobs_router`'s `JobRunner` leaves at
    its defaults, so tests can preview against a fake source without a
    real fixtures directory. `docker` adds the hints a run's folder errors
    get in the Docker quickstart (#139). A folder preview keeps what it read
    from Word documents in `kept` for the next one (#222)."""
    router = APIRouter(prefix="/configs", tags=["configs"])

    def load_detail(config_id: str, unsaved: dict[str, Any] | None) -> ConfigDetail:
        try:
            if unsaved is None:
                return store.get_config(config_id)
            return store.check_update(config_id, unsaved)
        except ConfigNotFoundError as exc:
            raise HTTPException(404, "Config not found") from exc
        except ConfigSchemaValidationError as exc:
            raise from_validation_error(exc) from exc

    def build_adapter(detail: ConfigDetail) -> tuple[Any, Any]:
        source_entry = sources.get(detail.source_type)
        build_config = config_from_dict.get(detail.source_type)
        if source_entry is None or build_config is None:
            raise HTTPException(422, f"No pipeline support for source_type {detail.source_type!r}")
        adapter_cls, _path_loader = source_entry
        config = build_config(detail.data)
        return adapter_cls(config), config

    @router.get("/{config_id}/samples", response_model=SamplesOut)
    async def list_samples(config_id: str) -> SamplesOut:
        detail = load_detail(config_id, None)
        adapter, _config = build_adapter(detail)
        catalog = _discover_fixtures(detail.source_type, adapter, fixtures_dir)
        return SamplesOut(
            source_type=detail.source_type,
            fixtures=catalog.ids if catalog is not None else [],
            accepts_upload=detail.source_type in _UPLOAD_EXTENSION_BY_SOURCE_TYPE,
        )

    def preview_folder(
        detail: ConfigDetail, adapter: Any, config: Any, source_path: str, document: str | None
    ) -> ExtractionResultOut:
        """Runs in a worker thread: a whole folder's dry run can take a while,
        and the event loop has other requests to answer meanwhile."""
        if detail.source_type not in FOLDER_SOURCES:
            raise HTTPException(
                422,
                f"{detail.source_type!r} configs preview against the sample project only; "
                "a source_path preview needs a folder source",
            )
        used(source_path)
        listed: list[SourceDoc] | None = None
        if isinstance(adapter, DocxSourceAdapter) and kept is not None:
            adapter.kept = kept.session()
        by_name, documents = discover_folder(adapter, source_path, docker, hide)
        if isinstance(adapter, DocxSourceAdapter):
            listed = list(by_name.values())
        chosen = document if document is not None else documents[0]
        target = by_name.get(chosen)
        if target is None:
            raise HTTPException(404, hide(f"Document {chosen!r} not found in '{source_path}'"))

        names: dict[str, str] = {}
        counts: Counter[str] = Counter()
        to_check: list[DocumentToCheckOut] = []
        every: dict[str, ExtractionResult] = {}
        try:
            result = _run_dryrun_for_doc(
                adapter, source_path, config, target.doc_id, names, counts, to_check, every, listed
            )
        except HTTPException as exc:
            raise HTTPException(exc.status_code, hide(str(exc.detail))) from exc
        labels = {doc.doc_id: name for name, doc in by_name.items()}
        layouts = [layout.id for layout in getattr(config, "layouts", ())]
        missed, other_form = missed_lists(every, labels)
        out = _to_extraction_result_out(result, names)
        out.folder = FolderSummaryOut(
            documents=documents,
            document=chosen,
            entity_counts=dict(sorted(counts.items())),
            documents_to_check=to_check,
            layouts=layout_summaries(every, labels, layouts) if detail.source_type == "docx" else [],
            missed=missed,
            other_form=other_form,
        )
        return out

    @router.post("/preview", response_model=ExtractionResultOut)
    async def preview_new_config(
        source_type: str = Form(),
        data: str = Form(),
        source_path: str = Form(),
        document: str | None = Form(default=None),
    ) -> ExtractionResultOut:
        """What an unsaved new config, such as a suggested draft (#153),
        reads in the user's folder. Nothing is written."""
        try:
            detail = check_new(source_type, _parse_unsaved_data(data))
        except ConfigSchemaValidationError as exc:
            raise from_validation_error(exc) from exc
        if not source_path.strip():
            raise HTTPException(422, "source_path can't be blank")
        adapter, config = build_adapter(detail)
        return await asyncio.to_thread(preview_folder, detail, adapter, config, source_path, document)

    @router.post("/{config_id}/preview", response_model=ExtractionResultOut)
    async def preview_config(
        config_id: str,
        fixture_id: str | None = Form(default=None),
        sample: UploadFile | None = File(default=None),
        source_path: str | None = Form(default=None),
        document: str | None = Form(default=None),
        data: str | None = Form(default=None),
    ) -> ExtractionResultOut:
        if sum(given is not None for given in (fixture_id, sample, source_path)) != 1:
            raise HTTPException(
                422, "Provide exactly one of fixture_id, sample (uploaded file) or source_path"
            )
        if document is not None and source_path is None:
            raise HTTPException(422, "document names a document under source_path; give source_path too")

        unsaved = _parse_unsaved_data(data) if data is not None else None
        detail = load_detail(config_id, unsaved)
        adapter, config = build_adapter(detail)

        if source_path is not None:
            if not source_path.strip():
                raise HTTPException(422, "source_path can't be blank")
            return await asyncio.to_thread(preview_folder, detail, adapter, config, source_path, document)

        if fixture_id is not None:
            catalog = _discover_fixtures(detail.source_type, adapter, fixtures_dir)
            if catalog is None:
                raise HTTPException(
                    422, f"No fixtures available for source_type {detail.source_type!r}"
                )
            target = catalog.docs.get(fixture_id)
            if target is None:
                raise HTTPException(404, f"Fixture {fixture_id!r} not found")

            names: dict[str, str] = {}
            result = _run_dryrun_for_doc(adapter, catalog.source_path, config, target.doc_id, names)
            return _to_extraction_result_out(result, names)

        assert sample is not None
        if detail.source_type not in _UPLOAD_EXTENSION_BY_SOURCE_TYPE:
            raise HTTPException(
                422,
                f"{detail.source_type!r} configs preview against a fixture_id only; "
                "an uploaded sample can't stand in for a tracker project or a repository",
            )
        content = await sample.read()
        with TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            _place_upload(tmp_path, detail.source_type, config, sample.filename or "sample", content)

            docs = adapter.discover(str(tmp_path))
            if not docs:
                raise HTTPException(
                    422,
                    f"Uploaded sample was not recognized as a {detail.source_type!r} document",
                )
            target = docs[0]

            upload_names: dict[str, str] = {}
            result = _run_dryrun_for_doc(adapter, str(tmp_path), config, target.doc_id, upload_names)
            return _to_extraction_result_out(result, upload_names)

    return router
