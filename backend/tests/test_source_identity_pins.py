"""The ids and config fingerprints the Obsidian, docx and Azure DevOps sources
give the fixtures, pinned (#30).

A different id orphans what a graph already holds, and a different fingerprint
makes every user's documents be read again (#172). So a failure here is a change
every user feels: update a pin only when that is meant, as with a raised
`parser_version`."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from app.pipeline import core
from app.pipeline.fingerprint import config_fingerprint
from app.pipeline.registry import SOURCES
from app.pipeline.sinks.dryrun import DryRunSink

FIXTURES = Path(__file__).resolve().parent / "fixtures"

FINGERPRINTS = [
    (
        "obsidian",
        "obsidian_config.yml",
        "593ca50457cf3b832858e5157d64887cd1b826bed5a3ce6130a3ef823a6cccbb",
    ),
    (
        "obsidian",
        "obsidian_frontmatter_config.yml",
        "af81807a133994dd1666c92439daa8a3a810377202fcff402d92950ff5445382",
    ),
    (
        "docx",
        "br_requirements.yml",
        "dcef16da4e6d28e2a9596ecdcde2f52eba15934d7e67a17f639ceb2c370e2a57",
    ),
    (
        "docx",
        "prose_recall_fixture.yml",
        "0f66e86f4e5a47a720629f0b009cbca7425b46706f8f17533288dff07c5fde7b",
    ),
    (
        "azure_devops",
        "azure_devops_config.yml",
        "8f45d8e281727b296ad139faad4a8f6cc932d4aeac726842c9d81d856f313510",
    ),
]

# source_type, config, source folder, source key -> number of documents, digest
# of every document, node and edge id.
IDS = [
    ("obsidian", "obsidian_config.yml", "vault", "", 10, "610fc62de77794e4"),
    ("obsidian", "obsidian_config.yml", "vault", "0123456789abcdef", 10, "ccb598e251505074"),
    ("obsidian", "obsidian_frontmatter_config.yml", "vault_frontmatter", "", 8, "b13601a673c00f92"),
    ("obsidian", "obsidian_frontmatter_config.yml", "vault_frontmatter", "0123456789abcdef", 8, "731362c416f9aee2"),
    ("docx", "br_requirements.yml", "docs", "", 3, "a50aa9223fde2e8f"),
    ("docx", "br_requirements.yml", "docs", "0123456789abcdef", 3, "558e84553bad3cab"),
    ("azure_devops", "azure_devops_config.yml", "azure_devops", "", 5, "01d7fb644b5a228c"),
]


def fingerprint_of(source_type: str, config_name: str, empty: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    """The fingerprint `Pipeline.run` takes, whatever it passes to take it. The
    folder sources read an empty folder: the config alone decides it."""
    factory, load_config = SOURCES[source_type]
    config = load_config(str(FIXTURES / config_name))
    taken: list[str] = []

    def recording(*args: Any, **kwargs: Any) -> str:
        taken.append(config_fingerprint(*args, **kwargs))
        return taken[-1]

    monkeypatch.setattr(core, "config_fingerprint", recording)
    source_path = f"fixture:{FIXTURES / 'azure_devops'}" if source_type == "azure_devops" else str(empty)
    core.Pipeline().run(factory(config), source_path, [DryRunSink()], config, lambda doc_id, fraction: None)
    [fingerprint] = taken
    return fingerprint


def ids_of(source_type: str, config_name: str, folder: str, key: str) -> tuple[int, str]:
    factory, load_config = SOURCES[source_type]
    config = load_config(str(FIXTURES / config_name))
    source = factory(config)
    if key:
        source.source_key = key
    source_path = str(FIXTURES / folder)
    if source_type == "azure_devops":
        source_path = f"fixture:{source_path}"
    sink = DryRunSink()
    result = core.Pipeline().run(source, source_path, [sink], config, lambda doc_id, fraction: None)
    assert not [s for s in result.doc_statuses if s.outcome == "failed"], result.doc_statuses
    ids = sorted(
        [
            doc_id,
            sorted(e.id for e in extraction.entities),
            sorted([r.from_id, r.type, r.to_id] for r in extraction.relationships),
        ]
        for doc_id, extraction in sink.results.items()
    )
    return len(ids), hashlib.sha256(json.dumps(ids).encode()).hexdigest()[:16]


@pytest.mark.parametrize("source_type, config_name, expected", FINGERPRINTS)
def test_the_fingerprint_is_unchanged(
    source_type: str, config_name: str, expected: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert fingerprint_of(source_type, config_name, tmp_path, monkeypatch) == expected


@pytest.mark.parametrize("source_type, config_name, folder, key, documents, digest", IDS)
def test_the_ids_are_unchanged(
    source_type: str, config_name: str, folder: str, key: str, documents: int, digest: str
) -> None:
    assert ids_of(source_type, config_name, folder, key) == (documents, digest)
