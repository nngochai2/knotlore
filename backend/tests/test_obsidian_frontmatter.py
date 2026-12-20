"""YAML frontmatter in the Obsidian adapter (#60, ADR-0043): entity type,
status and configured properties, with the block stripped from the body
before classification and link extraction. The vault under
`fixtures/vault_frontmatter` is separate from the golden vault so NAA's
parity snapshot (ADR-0007) stays untouched."""

from dataclasses import replace
from datetime import date, datetime
from pathlib import Path

import pytest

from app.pipeline.sources.obsidian import (
    FrontmatterConfig,
    ObsidianSourceAdapter,
    ObsidianSourceConfig,
    classify_note,
    coerce_property,
    load_config,
    resolve_status,
    split_frontmatter,
)

FIXTURES = Path(__file__).resolve().parent / "fixtures"
VAULT = FIXTURES / "vault_frontmatter"
CONFIG_PATH = FIXTURES / "obsidian_frontmatter_config.yml"


@pytest.fixture(scope="module")
def adapter_and_docs():
    adapter = ObsidianSourceAdapter(load_config(str(CONFIG_PATH)))
    return adapter, adapter.discover(str(VAULT))


def _extract(adapter_and_docs, name: str):
    adapter, docs = adapter_and_docs
    doc = next(d for d in docs if Path(d.path).stem == name)
    return adapter.extract(adapter.load(doc), None), adapter.load(doc)


# ── split_frontmatter ────────────────────────────────────────────────────


def test_split_frontmatter_returns_the_mapping_and_the_remaining_lines():
    data, rest = split_frontmatter(["---", "type: Rule", "domain: Billing", "---", "Body line"])
    assert data == {"type": "Rule", "domain": "Billing"}
    assert rest == ["Body line"]


def test_split_frontmatter_accepts_a_dots_closing_line():
    data, rest = split_frontmatter(["---", "a: 1", "...", "Body"])
    assert data == {"a": 1}
    assert rest == ["Body"]


def test_split_frontmatter_leaves_a_note_without_a_leading_block_untouched():
    lines = ["Intro", "---", "a: 1", "---"]
    assert split_frontmatter(lines) == ({}, lines)


def test_split_frontmatter_leaves_an_unclosed_block_untouched():
    lines = ["---", "a: 1", "Body but no closing delimiter"]
    assert split_frontmatter(lines) == ({}, lines)


def test_split_frontmatter_strips_invalid_yaml_but_returns_no_data():
    data, rest = split_frontmatter(["---", "type: [unclosed", "---", "Body"])
    assert data == {}
    assert rest == ["Body"]


def test_split_frontmatter_survives_a_date_yaml_parses_but_python_rejects():
    # `2026-02-30` is a valid YAML timestamp that datetime refuses (ValueError).
    data, rest = split_frontmatter(["---", "type: Rule", "d: 2026-02-30", "---", "Body"])
    assert data == {}
    assert rest == ["Body"]


def test_split_frontmatter_ignores_a_block_that_is_not_a_mapping():
    data, rest = split_frontmatter(["---", "- just", "- a list", "---", "Body"])
    assert data == {}
    assert rest == ["Body"]


def test_split_frontmatter_ignores_a_leading_byte_order_mark():
    data, rest = split_frontmatter(["﻿---", "a: 1", "---", "Body"])
    assert data == {"a": 1}
    assert rest == ["Body"]


# ── coerce_property ──────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "value,expected",
    [
        ("high", "high"),
        (3, 3),
        (0.5, 0.5),
        (True, True),
        (date(2026, 1, 15), "2026-01-15"),
        (datetime(2026, 1, 15, 9, 30), "2026-01-15T09:30:00"),
        (["a", "b"], ["a", "b"]),
        ([1, 2], [1, 2]),
        (["a", 1], ["a", "1"]),  # mixed lists are stringified: Neo4j wants homogeneous ones
        ([date(2026, 1, 15)], ["2026-01-15"]),
    ],
)
def test_coerce_property_keeps_what_neo4j_can_store(value, expected):
    assert coerce_property(value) == expected


@pytest.mark.parametrize(
    "value",
    [None, "", [], {"a": 1}, [{"a": 1}], ["a", {"b": 1}], float("nan"), float("inf"), [1.0, float("-inf")]],
)
def test_coerce_property_drops_empty_values_and_nested_maps(value):
    assert coerce_property(value) is None


# ── classify_note: frontmatter precedence ────────────────────────────────


def _config(**fm) -> ObsidianSourceConfig:
    return ObsidianSourceConfig(
        include_folders=("Project",),
        tags_folder="Tags",
        main_folder="Project",
        subfolder_type_map={"architecture": "ARCHITECTURE"},
        type_signals={"TASK": ("bug",)},
        rel_keywords={},
        frontmatter=FrontmatterConfig(type_map={"business rule": "RULE"}, **fm),
    )


def test_frontmatter_type_beats_the_subfolder():
    assert classify_note("T", "Architecture", "", _config(), {"type": "Business Rule"}) == (
        "RULE",
        "frontmatter:type",
    )


def test_frontmatter_type_matches_case_insensitively_and_trimmed():
    assert classify_note("T", "", "", _config(), {"type": "  BUSINESS rule "})[0] == "RULE"


def test_the_type_key_is_configurable_and_names_the_rule_id():
    config = _config(type_key="kind")
    assert classify_note("T", "", "", config, {"kind": "business rule"}) == ("RULE", "frontmatter:kind")
    assert classify_note("T", "", "", config, {"type": "business rule"}) == ("NOTE", "default")


@pytest.mark.parametrize("value", ["mystery", ["business rule"], 3, None, ""])
def test_an_unmapped_or_non_string_type_falls_through(value):
    assert classify_note("T", "Architecture", "", _config(), {"type": value}) == (
        "ARCHITECTURE",
        "subfolder:architecture",
    )
    assert classify_note("T", "", "a bug", _config(), {"type": value}) == ("TASK", "keyword-signal:TASK")


def test_without_a_frontmatter_config_the_type_key_is_ignored():
    config = ObsidianSourceConfig(
        include_folders=("Project",),
        tags_folder="Tags",
        main_folder="Project",
        subfolder_type_map={},
        type_signals={},
        rel_keywords={},
    )
    assert classify_note("T", "", "", config, {"type": "Business Rule"}) == ("NOTE", "default")


# ── the fixture vault, end to end ────────────────────────────────────────


def test_a_note_is_typed_from_its_frontmatter_whatever_its_folder(adapter_and_docs):
    result, _ = _extract(adapter_and_docs, "Late Fee Cap")
    entity = result.entities[0]
    assert (entity.type, entity.rule_id) == ("RULE", "frontmatter:type")

    result, _ = _extract(adapter_and_docs, "Gateway")  # lives under Architecture/
    assert result.entities[0].type == "RULE"

    result, _ = _extract(adapter_and_docs, "Invoice Approval")
    assert result.entities[0].type == "FLOW"


def test_frontmatter_status_and_configured_properties_land_on_the_entity(adapter_and_docs):
    result, _ = _extract(adapter_and_docs, "Late Fee Cap")
    props = result.entities[0].properties

    assert props["status"] == "Done"
    assert props["domain"] == "Billing"
    assert props["last_verified"] == "2026-01-15"  # a YAML date, as an ISO string
    assert props["confidence"] == "high"
    assert "owner" not in props  # not listed in property_keys
    assert props["subfolder"] == "Billing"


def test_a_configured_property_cannot_overwrite_reserved_provenance(adapter_and_docs):
    # The fixture config lists `origin`, and the note sets `origin: spoofed`.
    result, _ = _extract(adapter_and_docs, "Late Fee Cap")
    entity = result.entities[0]
    assert entity.origin == "extracted"
    assert "origin" not in entity.properties


def test_yaml_lines_do_not_reach_the_body_or_link_extraction(adapter_and_docs):
    result, loaded = _extract(adapter_and_docs, "Late Fee Cap")

    assert "type:" not in loaded.content
    assert loaded.content.startswith("Late fees never exceed")
    # The body's wikilink, and separately the `related:` property's (#71): no
    # YAML text reaches the body's keyword inference.
    assert [(r.type, r.properties["context"].startswith("frontmatter:")) for r in result.relationships] == [
        ("DEPENDS_ON", False),
        ("LINKS_TO", True),
    ]


def test_yaml_lines_do_not_feed_keyword_classification(adapter_and_docs):
    result, _ = _extract(adapter_and_docs, "Yaml Does Not Classify")  # YAML says "ticket", "bug", "fix"
    assert (result.entities[0].type, result.entities[0].rule_id) == ("NOTE", "default")
    assert result.relationships == ()  # "depends on" in the YAML is not a keyword


def test_an_unmapped_type_falls_through_to_keyword_scoring(adapter_and_docs):
    result, _ = _extract(adapter_and_docs, "Unmapped Type")
    assert (result.entities[0].type, result.entities[0].rule_id) == ("TASK", "keyword-signal:TASK")


def test_invalid_yaml_is_stripped_and_does_not_fail_the_document(adapter_and_docs):
    result, loaded = _extract(adapter_and_docs, "Invalid Yaml")

    assert loaded.content == "Nothing else to say here."
    entity = result.entities[0]
    assert (entity.type, entity.rule_id) == ("NOTE", "default")  # "ticket ... bug" was only in the YAML
    assert entity.properties["status"] == ""
    assert "domain" not in entity.properties


def test_the_naa_header_still_works_after_the_frontmatter(adapter_and_docs):
    result, loaded = _extract(adapter_and_docs, "Header And Frontmatter")
    entity = result.entities[0]

    assert entity.type == "ARCHITECTURE"  # no frontmatter type: the subfolder decides
    assert entity.properties["status"] == "wip"  # frontmatter has no status: the header's is used
    assert entity.properties["header_created_at"] == "2026-03-02T09:30"
    assert entity.properties["domain"] == "Billing"
    assert loaded.content.strip().startswith("This note carries both")


def test_a_note_without_frontmatter_is_unchanged(adapter_and_docs):
    result, loaded = _extract(adapter_and_docs, "No Frontmatter")
    assert loaded.content == "A plain note, in NAA's format, with nothing at the top."
    assert result.entities[0].properties == {"subfolder": "Notes", "status": "", "header_created_at": ""}


def test_frontmatter_status_wins_over_the_header_status():
    assert resolve_status({"status": "Done"}, "wip") == "Done"
    assert resolve_status({}, "wip") == "wip"
    assert resolve_status({"status": ["Done"]}, "wip") == "wip"  # non-scalars are ignored
    assert resolve_status({"status": date(2026, 1, 15)}, "") == "2026-01-15"


@pytest.mark.parametrize("value", [True, False])
def test_a_boolean_status_is_ignored_because_yaml_reads_yes_and_no_as_booleans(value):
    # `status: no` / `status: yes` parse to booleans; "False" is not a status.
    assert resolve_status({"status": value}, "wip") == "wip"


# ── edges from frontmatter: tags and links in properties (#71) ────────────

_EDGE_CONFIG = ObsidianSourceConfig(
    include_folders=("Project",),
    tags_folder="Tags",
    main_folder="Project",
    subfolder_type_map={},
    type_signals={},
    rel_keywords={"depends on": "DEPENDS_ON", "uses": "USES"},
)


def _edges_of(
    tmp_path: Path, note: str, config: ObsidianSourceConfig = _EDGE_CONFIG
) -> list[tuple[str, str, object]]:
    """(target title, type, context) of each edge the note `Source` writes, in
    a vault that also holds the notes Auth and Billing, and two tag notes."""
    vault = tmp_path / "vault"
    files = {
        "Project/Source.md": note,
        "Project/Auth.md": "auth",
        "Project/Billing.md": "billing",
        "Tags/backend.md": "",
        "Tags/Urgent.md": "",
    }
    for name, text in files.items():
        path = vault / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    adapter = ObsidianSourceAdapter(config)
    docs = {Path(d.path).stem: d for d in adapter.discover(str(vault))}
    titles = {d.doc_id: title for title, d in docs.items()}
    result = adapter.extract(adapter.load(docs["Source"]), None)
    return [(titles[r.to_id], r.type, r.properties["context"]) for r in result.relationships]


def _tag(title: str) -> tuple[str, str, str]:
    return (title, "TAGGED_WITH", "frontmatter:tags")


@pytest.mark.parametrize(
    "tags",
    [
        "tags: [backend, urgent]",
        "tags:\n  - '#backend'\n  - URGENT",
        "tags: backend, urgent",
        "tags: '#backend #urgent'",
        "tag: backend urgent",
    ],
)
def test_frontmatter_tags_link_to_the_tag_notes(tmp_path: Path, tags: str) -> None:
    edges = _edges_of(tmp_path, f"---\n{tags}\n---\nbody")

    assert [(to, rel) for to, rel, _ in edges] == [("backend", "TAGGED_WITH"), ("Urgent", "TAGGED_WITH")]


def test_a_tag_only_ever_resolves_to_a_note_in_the_tags_folder(tmp_path: Path) -> None:
    # `Auth` is an ordinary note, `missing` has none, and a nested tag isn't split.
    assert _edges_of(tmp_path, "---\ntags: [auth, missing, project/backend]\n---\n") == []


@pytest.mark.parametrize(
    "value",
    ['"[[Auth]]"', '"see [[Auth|the service]] for this"', '["[[Auth]]", "plain text", 3]'],
)
def test_a_link_in_a_property_is_typed_by_the_property_name(tmp_path: Path, value: str) -> None:
    edges = _edges_of(tmp_path, f"---\ndepends_on: {value}\n---\n")

    assert edges == [("Auth", "DEPENDS_ON", "frontmatter:depends_on")]


def test_every_property_is_read_and_an_unmatched_name_is_a_plain_link(tmp_path: Path) -> None:
    note = '---\nDepends-On: "[[Auth]]"\nowner: ["[[Billing]]", "[[Nobody]]"]\n---\n'

    assert _edges_of(tmp_path, note) == [
        ("Auth", "DEPENDS_ON", "frontmatter:Depends-On"),
        ("Billing", "LINKS_TO", "frontmatter:owner"),
    ]


def test_status_and_the_configured_type_key_are_not_read_for_links(tmp_path: Path) -> None:
    config = replace(_EDGE_CONFIG, frontmatter=FrontmatterConfig(type_key="kind"))
    note = '---\nkind: "[[Auth]]"\nstatus: "[[Auth]]"\ntype: "[[Billing]]"\n---\n'

    assert _edges_of(tmp_path, note, config) == [("Billing", "LINKS_TO", "frontmatter:type")]


@pytest.mark.parametrize(
    "block",
    ["tags: [unclosed\nuses: '[[Auth]]'", "- '[[Auth]]'", "nested: {uses: '[[Auth]]'}", "tags:\nuses:"],
)
def test_frontmatter_with_nothing_usable_gives_no_edges(tmp_path: Path, block: str) -> None:
    assert _edges_of(tmp_path, f"---\n{block}\n---\n") == []
