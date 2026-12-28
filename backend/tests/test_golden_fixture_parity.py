"""The Phase 1 exit gate (spec §10, ADR-0007): proves Loom's ported source
adapters preserve NAA's actual extraction behavior on the shared fixture
set, rather than silently drifting from it.

This test never imports or executes anything from NAA (a machine-local
sibling repo at `D:\\Cloned Projects\\NAA` that doesn't exist on a CI
runner) -- it only loads the golden snapshot JSON files committed under
`tests/fixtures/golden/`, which were produced by running NAA's *real*
current parsers once via `backend/scripts/generate_golden_fixture_snapshot.py`
(see that script's docstring for how/when to regenerate them). That keeps
this file 100% CI-safe while still gating on NAA's actual behavior.
"""

from collections.abc import Collection
import json
from pathlib import Path

from golden_fixture_normalize import (
    diff_records,
    docx_entity_key,
    edge_key,
    entity_key,
    normalize_loom_docx_entity,
    normalize_loom_obsidian_edge,
    normalize_loom_obsidian_entity,
)

from app.pipeline.core import Pipeline
from app.pipeline.rules.schema import load_rule_file
from app.pipeline.sources.docx import DocxSourceAdapter
from app.pipeline.sources.obsidian import ObsidianSourceAdapter, load_config
from app.pipeline.types import ExtractionResult, SinkReport

FIXTURES = Path(__file__).resolve().parent / "fixtures"
GOLDEN = FIXTURES / "golden"
VAULT = FIXTURES / "vault"
OBSIDIAN_CONFIG_PATH = FIXTURES / "obsidian_config.yml"
DOCS_DIR = FIXTURES / "docs"
DOCX_RULE_PATH = FIXTURES / "br_requirements.yml"


class _RecordingSink:
    """Same recording fake used by the other fixture integration tests
    (test_fixture_vault_integration.py, test_fixture_docs_integration.py)
    -- no live Neo4j needed to exercise discover -> load -> extract."""

    sink_type = "recording"

    def __init__(self) -> None:
        self.results: dict[str, ExtractionResult] = {}

    def write(self, doc_id: str, result: ExtractionResult) -> SinkReport:
        self.results[doc_id] = result
        return SinkReport(sink_type=self.sink_type)

    def delete_non_curated_for_doc(self, doc_id: str, *, keep: Collection[str] = ()) -> int:
        return 0


def _run_loom_obsidian():
    config = load_config(str(OBSIDIAN_CONFIG_PATH))
    source = ObsidianSourceAdapter(config)
    sink = _RecordingSink()
    Pipeline().run(
        source=source,
        source_path=str(VAULT),
        sinks=[sink],
        config=config,
        progress=lambda doc_id, fraction: None,
    )
    return sink


def _run_loom_docx():
    rule_file = load_rule_file(str(DOCX_RULE_PATH))
    source = DocxSourceAdapter(rule_file)
    sink = _RecordingSink()
    Pipeline().run(
        source=source,
        source_path=str(DOCS_DIR),
        sinks=[sink],
        config=rule_file,
        progress=lambda doc_id, fraction: None,
    )
    return sink, source


# Deliberate divergences from NAA's snapshot (ADR-0007: new behavior beyond the
# lift needs its own coverage). The snapshot JSON stays NAA's untouched output;
# each entry below says how Loom's edge is *expected* to differ, and the test
# fails if the divergence stops happening, so entries can't go stale.
# (from_id, to_id, NAA's type) -> Loom's type
_KNOWN_EDGE_DIVERGENCES = {
    # Fix Login Bug -> API Gateway. "...was caused by [[API Gateway]]" ends a
    # line and "See also [[Ghost Note]]" opens the next; NAA's +-60 char window
    # crossed the newline and typed the edge RELATES_TO. Loom scopes keyword
    # inference to the link's own line (#62, ADR-0007 amendment): CAUSED_BY.
    ("cf12bb4cfaf26753", "2f7ba5bc7be549be", "RELATES_TO"): "CAUSED_BY",
}


# Docx (#179, ADR-0007 amendment): NAA drops a row's empty cells and equal
# neighbours before reading columns by position, so `BR03 | (empty) | Ann` is a
# requirement titled "Ann". Loom keeps every cell (test_docx_cells.py). No
# fixture document has such a row, so the docx snapshot has no entry to adjust;
# test_no_docx_fixture_has_a_row_loom_reads_differently fails if one ever does.


def _apply_known_divergences(edges: list[dict]) -> list[dict]:
    expected = [dict(e) for e in edges]
    for (from_id, to_id, naa_type), loom_type in _KNOWN_EDGE_DIVERGENCES.items():
        matches = [e for e in expected if (e["from_id"], e["to_id"], e["type"]) == (from_id, to_id, naa_type)]
        assert len(matches) == 1, f"stale known divergence: {(from_id, to_id, naa_type)}"
        matches[0]["type"] = loom_type
    return expected


def test_obsidian_adapter_matches_naas_golden_snapshot():
    golden = json.loads((GOLDEN / "obsidian_vault.json").read_text(encoding="utf-8"))
    golden["edges"] = _apply_known_divergences(golden["edges"])
    sink = _run_loom_obsidian()

    actual_entities = [
        normalize_loom_obsidian_entity(entity) for result in sink.results.values() for entity in result.entities
    ]
    actual_edges = [
        normalize_loom_obsidian_edge(rel) for result in sink.results.values() for rel in result.relationships
    ]

    problems = diff_records(golden["entities"], actual_entities, entity_key, "obsidian entity")
    problems += diff_records(golden["edges"], actual_edges, edge_key, "obsidian edge")

    assert not problems, "\n".join(problems)


def test_obsidian_golden_snapshot_is_non_trivial():
    # Guards against a vacuously-passing gate (e.g. an empty/corrupted
    # snapshot that would make the diff above trivially empty).
    golden = json.loads((GOLDEN / "obsidian_vault.json").read_text(encoding="utf-8"))
    assert len(golden["entities"]) >= 8
    assert len(golden["edges"]) > 0


def test_docx_adapter_matches_naas_golden_snapshot():
    golden = json.loads((GOLDEN / "docx_fixtures.json").read_text(encoding="utf-8"))
    sink, source = _run_loom_docx()
    docs_by_id = {d.doc_id: Path(d.path).name for d in source.discover(str(DOCS_DIR))}

    problems: list[str] = []
    for doc_id, result in sink.results.items():
        filename = docs_by_id[doc_id]
        actual_entities = [normalize_loom_docx_entity(e) for e in result.entities]
        problems += diff_records(
            golden[filename]["entities"], actual_entities, docx_entity_key, f"docx entity ({filename})"
        )

    assert not problems, "\n".join(problems)


def test_docx_golden_snapshot_covers_every_fixture_file():
    golden = json.loads((GOLDEN / "docx_fixtures.json").read_text(encoding="utf-8"))
    assert set(golden.keys()) == {"plain_prose.docx", "with_tables.docx", "zero_extraction.docx"}
    # Matches the checked-in fixture set's known shape (spec §11): only
    # the table fixture produces requirement entities.
    assert golden["plain_prose.docx"]["entities"] == []
    assert golden["zero_extraction.docx"]["entities"] == []
    assert len(golden["with_tables.docx"]["entities"]) == 2


def test_no_docx_fixture_has_a_row_loom_reads_differently():
    documents = DocxSourceAdapter(load_rule_file(str(DOCX_RULE_PATH))).discover(str(DOCS_DIR))

    assert documents
    # The adapter gives a former hash only to a document with such a row.
    assert [d.label for d in documents if d.former_hash] == []
