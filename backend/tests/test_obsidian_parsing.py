"""Tests for the pure parsing functions ported from NAA/pipeline/src/parser.py
(ADR-0001) into pipeline/sources/obsidian.py, adapted to read config from YAML
(ADR-0004) instead of hardcoded constants.
"""

import pytest

from app.pipeline.sources.obsidian import (
    ObsidianSourceConfig,
    classify_note,
    extract_wikilinks_from_text,
    infer_relationship,
    parse_header,
)

REL_KEYWORDS = {
    "depends on": "DEPENDS_ON",
    "extends": "EXTENDS",
    "uses": "USES",
    "connects to": "CONNECTS_TO",
    "implements": "IMPLEMENTS",
    "see also": "RELATES_TO",
    "related to": "RELATES_TO",
    "fixes": "FIXES",
    "resolves": "RESOLVES",
    "caused by": "CAUSED_BY",
    "follows": "FOLLOWS",
    "violates": "VIOLATES",
}


def _config(**overrides: object) -> ObsidianSourceConfig:
    defaults: dict[str, object] = dict(
        include_folders=("Project",),
        tags_folder="Tags",
        main_folder="Project",
        subfolder_type_map={
            "architecture": "ARCHITECTURE",
            "tasks": "TASK",
            "conventions": "CONVENTION",
            "business": "BUSINESS_TERM",
        },
        type_signals={
            "TASK": ("bug", "fix", "ticket"),
            "ARCHITECTURE": ("service", "api", "database"),
            "CONVENTION": ("convention", "pattern", "standard"),
            "BUSINESS_TERM": ("definition", "glossary", "term"),
        },
        rel_keywords=REL_KEYWORDS,
    )
    defaults.update(overrides)
    return ObsidianSourceConfig(**defaults)  # type: ignore[arg-type]


# ── infer_relationship ────────────────────────────────────────────────────


def test_infer_relationship_matches_keyword_case_insensitively():
    assert infer_relationship("This service DEPENDS ON the auth module", REL_KEYWORDS) == "DEPENDS_ON"


def test_infer_relationship_defaults_to_links_to_when_no_keyword_matches():
    assert infer_relationship("just a passing mention", REL_KEYWORDS) == "LINKS_TO"


# ── extract_wikilinks_from_text ──────────────────────────────────────────


def test_extracts_simple_wikilink_with_default_relationship():
    links = extract_wikilinks_from_text("See [[Some Note]] for details.", REL_KEYWORDS)
    assert len(links) == 1
    assert links[0].target == "Some Note"
    assert links[0].alias == "Some Note"
    assert links[0].relationship == "LINKS_TO"
    assert links[0].is_tag_link is False


def test_extracts_aliased_wikilink():
    links = extract_wikilinks_from_text("See [[Some Note|a friendlier name]].", REL_KEYWORDS)
    assert len(links) == 1
    assert links[0].target == "Some Note"
    assert links[0].alias == "a friendlier name"


def test_extracts_wikilink_with_inferred_relationship_from_context():
    links = extract_wikilinks_from_text("This module depends on [[Auth Service]] heavily.", REL_KEYWORDS)
    assert len(links) == 1
    assert links[0].relationship == "DEPENDS_ON"


def test_image_embeds_are_not_treated_as_wikilinks():
    links = extract_wikilinks_from_text("Here is a diagram: ![[diagram.png]]", REL_KEYWORDS)
    assert links == []


def test_tag_section_links_get_tagged_with_relationship():
    links = extract_wikilinks_from_text("[[backend]] [[urgent]]", REL_KEYWORDS, is_tag_section=True)
    assert [link.relationship for link in links] == ["TAGGED_WITH", "TAGGED_WITH"]
    assert all(link.is_tag_link for link in links)


def test_wikilink_with_heading_anchor_captures_full_target():
    links = extract_wikilinks_from_text("See [[Some Note#Section Heading]].", REL_KEYWORDS)
    assert len(links) == 1
    assert links[0].target == "Some Note"


# ── relationship keyword scope (#62) ─────────────────────────────────────

KW = {"depends on": "DEPENDS_ON", "related to": "RELATES_TO"}


def _rels(text: str) -> list[tuple[str, str]]:
    return [(link.target, link.relationship) for link in extract_wikilinks_from_text(text, KW)]


def test_keyword_on_adjacent_line_does_not_leak():
    assert _rels("Related to: [[Alpha]]\nDepends on: [[Beta]]") == [
        ("Alpha", "RELATES_TO"),
        ("Beta", "DEPENDS_ON"),
    ]


def test_keyword_across_blank_line_does_not_leak():
    assert _rels("Related to: [[Alpha]]\n\nDepends on: [[Beta]]") == [
        ("Alpha", "RELATES_TO"),
        ("Beta", "DEPENDS_ON"),
    ]


def test_keyword_on_previous_line_does_not_type_a_plain_link():
    assert _rels("Depends on: [[Alpha]]\nSee [[Beta]]") == [
        ("Alpha", "DEPENDS_ON"),
        ("Beta", "LINKS_TO"),
    ]


def test_keyword_applies_to_every_link_on_a_long_line():
    text = "Depends on: [[A Really Long Note Name One]], [[Another Long Note Name Two]], [[Third Long Note Name]]"
    assert [rel for _, rel in _rels(text)] == ["DEPENDS_ON"] * 3


def test_nearest_keyword_before_link_wins_on_one_line():
    assert _rels("Related to [[A]], depends on [[B]]") == [
        ("A", "RELATES_TO"),
        ("B", "DEPENDS_ON"),
    ]


def test_keyword_after_the_link_does_not_apply():
    assert _rels("[[A]] depends on nothing") == [("A", "LINKS_TO")]


def test_crlf_line_endings_scope_to_own_line():
    assert _rels("Related to: [[Alpha]]\r\nDepends on: [[Beta]]") == [
        ("Alpha", "RELATES_TO"),
        ("Beta", "DEPENDS_ON"),
    ]


def test_infer_relationship_keyword_ending_nearer_the_link_wins():
    kw = {"related": "A_REL", "related to": "B_REL"}
    # "related to" ends later, so it is nearer the link and wins.
    assert infer_relationship("related to ", kw) == "B_REL"


def test_infer_relationship_keywords_ending_at_the_same_place_tie_by_dict_order():
    # "on" is a suffix of "depends on": both end at the same position.
    assert infer_relationship("depends on ", {"on": "FIRST", "depends on": "SECOND"}) == "FIRST"
    assert infer_relationship("depends on ", {"depends on": "SECOND", "on": "FIRST"}) == "SECOND"


# ── parse_header ──────────────────────────────────────────────────────────


def test_parse_header_extracts_iso_date_status_and_tags():
    lines = [
        "2026-07-01 10:30",
        "Status: #done",
        "Tags: [[backend]]",
        "  [[urgent]]",
        "Body starts here.",
    ]
    created_at, status, tag_links, body_start = parse_header(lines)

    assert created_at == "2026-07-01T10:30"
    assert status == "done"
    assert [link.target for link in tag_links] == ["backend", "urgent"]
    assert all(link.is_tag_link for link in tag_links)
    assert body_start == 4


@pytest.mark.parametrize("first_body_line", ["", "# OOP", "Inheritance lets [[Classes]] extend others."])
def test_parse_header_ends_the_tags_block_at_the_first_line_that_is_not_a_tag(first_body_line):
    lines = ["Status: #Started", "Tags: [[Java]]", first_body_line, "[[Classes]]", "  indented"]

    _created, status, tag_links, body_start = parse_header(lines)

    assert status == "Started"
    assert [link.target for link in tag_links] == ["Java"]
    assert body_start == 2


def test_parse_header_reads_a_multi_line_indented_tags_block():
    lines = ["Tags:", "  [[Java]]", "\t[[OOP]] [[Types]]", "[[Design]]", "", "Body."]

    _created, _status, tag_links, body_start = parse_header(lines)

    assert [link.target for link in tag_links] == ["Java", "OOP", "Types", "Design"]
    assert body_start == 4


def test_parse_header_still_reads_header_lines_that_follow_a_blank_line():
    lines = ["Tags: [[Java]]", "", "2026-07-01 10:30", "Status: #done", "Body."]

    created_at, status, _tag_links, body_start = parse_header(lines)

    assert (created_at, status, body_start) == ("2026-07-01T10:30", "done", 4)


def test_parse_header_does_not_resume_the_header_after_body_text():
    lines = ["Tags: [[Java]]", "", "See [[Classes]].", "Status: #quoted", "2026-07-01 10:30 standup"]

    created_at, status, _tag_links, body_start = parse_header(lines)

    assert (created_at, status, body_start) == ("", "", 1)


def test_parse_header_normalizes_eu_date_format():
    lines = ["01-07-2026 10:30", "Body content."]
    created_at, _status, _tags, _body_start = parse_header(lines)
    assert created_at == "2026-07-01T10:30"


def test_parse_header_with_no_recognized_fields_starts_body_at_zero():
    lines = ["Just a plain first line.", "More content."]
    created_at, status, tag_links, body_start = parse_header(lines)
    assert created_at == ""
    assert status == ""
    assert tag_links == []
    assert body_start == 0


# ── classify_note ─────────────────────────────────────────────────────────


def test_classify_note_prefers_subfolder_signal():
    config = _config()
    note_type, rule_id = classify_note("Random Title", "Architecture", "no signal words here", config)
    assert note_type == "ARCHITECTURE"
    assert rule_id == "subfolder:architecture"


def test_classify_note_maps_notes_onto_rule_flow_and_decision():
    config = _config(
        subfolder_type_map={"rules": "RULE", "flows": "FLOW"},
        type_signals={"DECISION": ("we decided", "decision record")},
    )
    assert classify_note("Late fee cap", "Rules", "", config) == ("RULE", "subfolder:rules")
    assert classify_note("Invoice approval", "Flows", "", config) == ("FLOW", "subfolder:flows")
    assert classify_note("Why Neo4j", "", "Decision record: we decided on Neo4j.", config) == (
        "DECISION",
        "keyword-signal:DECISION",
    )


def test_classify_note_falls_back_to_keyword_scoring_when_no_subfolder_hit():
    config = _config()
    note_type, rule_id = classify_note("A ticket about a bug", "", "we need to fix this bug soon", config)
    assert note_type == "TASK"
    assert rule_id == "keyword-signal:TASK"


def test_classify_note_defaults_to_note_when_nothing_matches():
    config = _config()
    note_type, rule_id = classify_note("Untitled", "", "nothing recognizable at all", config)
    assert note_type == "NOTE"
    assert rule_id == "default"


# ── inherited keywords: headings and parent bullets (#68) ─────────────────


def _types(text: str) -> dict[str, str]:
    return {link.target: link.relationship for link in extract_wikilinks_from_text(text, REL_KEYWORDS)}


def test_a_keyword_heading_types_the_list_beneath_it():
    text = "## Depends on\n- [[Auth Service]]\n- [[User Database]]\n"

    assert _types(text) == {"Auth Service": "DEPENDS_ON", "User Database": "DEPENDS_ON"}


def test_a_keyword_bullet_types_its_children():
    text = "- Depends on:\n  - [[Auth Service]]\n  - [[User Database]]\n"

    assert _types(text) == {"Auth Service": "DEPENDS_ON", "User Database": "DEPENDS_ON"}


def test_a_heading_is_matched_as_a_line_is():
    assert _types("## Things this depends on\n- [[A]]") == {"A": "DEPENDS_ON"}
    assert _types("## Uses, and what it depends on\n- [[A]]") == {"A": "DEPENDS_ON"}


def test_a_heading_types_link_only_lines_and_blank_lines_do_not_end_its_reach():
    text = "## Depends on\n\n- [[A]]\n\n- [[B]]\n\n[[C]], [[D]]\n"

    assert _types(text) == dict.fromkeys(["A", "B", "C", "D"], "DEPENDS_ON")


def test_the_first_prose_paragraph_ends_a_headings_reach():
    text = "## Depends on\n- [[A]]\n\nWe also looked at [[B]] once.\n\n- [[C]]\n"

    assert _types(text) == {"A": "DEPENDS_ON", "B": "LINKS_TO", "C": "LINKS_TO"}


def test_a_heading_of_the_same_or_a_higher_level_ends_its_reach():
    text = "## Depends on\n- [[A]]\n## Notes\n- [[B]]\n## Uses\n- [[C]]\n# Other\n- [[D]]\n"

    assert _types(text) == {"A": "DEPENDS_ON", "B": "LINKS_TO", "C": "USES", "D": "LINKS_TO"}


def test_a_subheading_inherits_unless_it_has_its_own_keyword():
    text = "## Depends on\n### Services\n- [[A]]\n### Uses\n- [[B]]\n### Stores\n- [[C]]\n"

    assert _types(text) == {"A": "DEPENDS_ON", "B": "USES", "C": "DEPENDS_ON"}


def test_prose_under_a_subheading_ends_the_outer_headings_reach_too():
    text = "## Depends on\n### Services\nSome prose.\n### Stores\n- [[A]]\n"

    assert _types(text) == {"A": "LINKS_TO"}


def test_a_keyword_bullet_types_every_deeper_descendant_but_no_sibling():
    text = (
        "- Depends on:\n"
        "  - [[A]]\n"
        "    - [[B]]\n"
        "  - Uses:\n"
        "    - [[C]]\n"
        "  - [[D]]\n"
        "- [[Sibling]]\n"
    )

    assert _types(text) == {
        "A": "DEPENDS_ON", "B": "DEPENDS_ON", "C": "USES", "D": "DEPENDS_ON", "Sibling": "LINKS_TO",
    }


def test_nothing_after_the_list_ends_is_typed_by_its_bullets():
    text = "- Depends on:\n  - [[A]]\n\n[[B]]\n\nProse.\n\n  - [[C]]\n"

    assert _types(text) == {"A": "DEPENDS_ON", "B": "LINKS_TO", "C": "LINKS_TO"}


def test_a_link_only_line_indented_under_a_keyword_bullet_is_its_descendant():
    assert _types("- Depends on:\n  [[A]]\n") == {"A": "DEPENDS_ON"}


def test_a_tab_counts_as_four_columns():
    # A tab-indented child of a space-indented parent, and the reverse.
    assert _types("  - Depends on:\n\t- [[A]]\n") == {"A": "DEPENDS_ON"}
    assert _types("\t- Depends on:\n    - [[B]]\n") == {"B": "LINKS_TO"}


def test_inheritance_works_on_crlf_text():
    text = "## Depends on\r\n- [[A]]\r\n\r\n- Uses:\r\n  - [[B]]\r\n\r\nProse [[C]].\r\n"

    assert _types(text) == {"A": "DEPENDS_ON", "B": "USES", "C": "LINKS_TO"}


def test_the_links_own_line_beats_a_parent_bullet_which_beats_a_heading():
    text = "## Extends\n- Uses:\n  - [[A]]\n  - depends on [[B]]\n- [[C]]\n"

    assert _types(text) == {"A": "USES", "B": "DEPENDS_ON", "C": "EXTENDS"}


def test_numbered_and_star_lists_are_lists():
    assert _types("## Depends on\n1. [[A]]\n* [[B]]\n+ [[C]]\n") == dict.fromkeys("ABC", "DEPENDS_ON")


def test_a_link_title_on_a_heading_or_bullet_is_not_a_keyword():
    text = "## About [[Uses of Redis]]\n- [[A]]\n- see [[Depends on everything]]\n  - [[B]]\n"

    assert _types(text)["A"] == "LINKS_TO"
    assert _types(text)["B"] == "LINKS_TO"


def test_a_code_fence_ends_a_headings_reach_and_holds_no_headings():
    text = "## Depends on\n```\n# uses\n```\n- [[A]]\n"

    assert _types(text) == {"A": "LINKS_TO"}
