from typing import Any, Protocol, runtime_checkable

from app.pipeline.types import ExtractionResult, LoadedDoc, SourceDoc


@runtime_checkable
class SourceAdapter(Protocol):
    source_type: str  # "obsidian" | "docx" | ...

    # An adapter whose links are resolved against the other documents found, so
    # that an unchanged document can gain one when another appears, also sets
    # `links_resolve_against_other_documents = True` (#109). The pipeline then
    # loads and extracts unchanged documents again when the Instance records a
    # new one, so only set it where that is cheap and calls no model. Such a
    # relationship's `to_id` must be the target's `doc_id`.

    # An adapter also declares `parser_version`, an int raised in a release that
    # reads the same file and config differently. The pipeline then reads its
    # unchanged documents again once (#172).

    # An adapter whose config has settings that decide which documents there are
    # and never what one says, such as how far back to read, names those
    # top-level settings in `unfingerprinted_settings`, a frozenset[str].
    # Changing one then reads no unchanged document again (ADR-0048).

    def discover(self, source_path: str) -> list[SourceDoc]:
        """Enumerate documents under `source_path`."""
        ...

    def load(self, doc: SourceDoc) -> LoadedDoc:
        """Read one document into text + structural metadata.

        For Obsidian: wikilinks are emitted as explicit edges here, tagged
        origin='explicit' — they bypass extraction inference.
        """
        ...

    def extract(self, loaded: LoadedDoc, config: Any) -> ExtractionResult:
        """Turn a loaded document into entities/relationships.

        Not in the spec's original two-method sketch — added because
        Obsidian's wikilink-target resolution needs cross-document state
        (a title -> node_id map built once per vault in `discover()`) that
        only the adapter instance can hold. Docx implements this too, just
        without needing that state.
        """
        ...


@runtime_checkable
class KeyedSource(SourceAdapter, Protocol):
    """A folder source, whose `doc_id`s and node ids include the Instance's
    source key (ADR-0044). The key and `SourceDoc.id_name`, or the `label`
    where there is none, determine a document's id: `document_id(key, name)`."""

    source_key: str


@runtime_checkable
class WarningSource(SourceAdapter, Protocol):
    """A source that can have something to tell the user about a run as a whole,
    such as that it left part of the source out (#196). A warning about one
    document belongs on its `ExtractionResult` instead: an unchanged document
    isn't read again, so it would not show on the next run."""

    def run_warnings(self) -> list[str]:
        """Whole sentences for a person, for the source just discovered. The
        pipeline asks right after `discover`, on every run, so they must follow
        from `discover` alone: `load` and `extract` are skipped for unchanged
        documents. They don't make the run fail."""
        ...


class SourceUnavailableError(Exception):
    """`discover` couldn't see everything it was asked to. It must not return a
    partial list: the pipeline treats a missing document as removed (#122)."""


class SourceNotFoundError(SourceUnavailableError):
    """The source folder itself doesn't exist."""


class EmptySourceError(SourceUnavailableError):
    """A run found no documents where its Instance has some recorded, and
    wasn't told that's expected (#139). An empty folder can be a Docker mount
    whose host folder is gone, so nothing is removed."""


class UnreadableDocumentError(Exception):
    """A document couldn't be opened. Its message is for a person, on any
    machine (#211); what the library said is the cause, for the run's details."""
