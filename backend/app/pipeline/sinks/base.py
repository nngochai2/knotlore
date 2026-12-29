from collections.abc import Collection
from typing import Literal, Protocol, runtime_checkable

from app.pipeline.types import DeleteReport, ExtractionResult, SinkReport

SinkType = Literal["neo4j", "chroma", "dryrun"]

# The sinks that write ids into the graph. An Instance with none of them is a
# dry run, and counts for nothing in deciding source keys (ADR-0044).
GRAPH_SINKS: frozenset[SinkType] = frozenset({"neo4j"})


class GraphUpgradeError(Exception):
    """The graph couldn't be brought up to what this version writes, so
    nothing is written to it (ADR-0050)."""


@runtime_checkable
class SinkAdapter(Protocol):
    sink_type: SinkType

    def write(self, doc_id: str, result: ExtractionResult) -> SinkReport: ...

    def delete_non_curated_for_doc(
        self, doc_id: str, *, keep: Collection[str] = ()
    ) -> DeleteReport:
        """Remove origin='extracted' AND origin='explicit' elements sourced
        from doc_id. Never touches origin='curated'. See §6.1, §6.2,
        ADR-0009. `keep` holds the ids of nodes the caller is about to write
        again: they stay, stripped of the properties of the last write, so
        other documents' edges into them survive.
        Tombstoned edges (§6.4, ADR-0010) are left out of the
        rewrite by `Pipeline.run`, before any sink sees them.

        Returns both how much was deleted and any curated edges left
        resting on content that no longer exists as a result (§6.3) — a
        curated edge is never itself deleted, only flagged.
        """
        ...
