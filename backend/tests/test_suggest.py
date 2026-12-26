"""Deterministic config suggestions (#153, ADR-0046).

Golden tests: the same folder always gives the same draft, byte for byte,
with keys and lists sorted. The fixtures are synthetic: a vault shaped like
the maintainer's (numbered folders, NAA headers, links in ordinary
sentences, `## References`), a vault with type-named folders, frontmatter
and keyword phrasing, and the bundled Word sample. Rerun with
`REGEN_SUGGEST_GOLDEN=1` to rewrite a golden file, then review its diff.
"""

from __future__ import annotations

import json
import os
import shutil
from itertools import count
from pathlib import Path

import pytest
from docx import Document

from app.pipeline.sources.base import SourceNotFoundError, SourceUnavailableError
from app.pipeline.sources.obsidian import obsidian_config_from_dict
from app.pipeline.sources.obsidian_schema import validate_obsidian_config
from app.pipeline.rules.schema import validate_rule_file
from app.pipeline.suggest import EmptyFolderError, as_dict, suggest_config
from app.pipeline.suggest.docx import DocxTables, suggest_docx
from app.pipeline.suggest.obsidian import (
    HEADING_MIN_SHARE,
    KEYWORD_MIN_NOTES,
    NoteFile,
    suggest_obsidian,
)
from app.pipeline.suggest.types import Limits

FIXTURES = Path(__file__).parent / "fixtures"
SUGGEST = FIXTURES / "suggest"
GOLDEN = FIXTURES / "golden"


def _dump(value: object) -> str:
    return json.dumps(value, indent=2, ensure_ascii=False) + "\n"


def _golden(name: str, result: dict[str, object]) -> None:
    path = GOLDEN / name
    text = _dump(result)
    if os.environ.get("REGEN_SUGGEST_GOLDEN") == "1":
        path.write_text(text, encoding="utf-8", newline="\n")
    assert text == path.read_text(encoding="utf-8"), f"{name} differs; rerun with REGEN_SUGGEST_GOLDEN=1 and review"


def _copy(tmp_path: Path, name: str) -> Path:
    # Under a folder name of the user's own, so no path leaks into the result.
    target = tmp_path / "My Folder"
    shutil.copytree(SUGGEST / name, target)
    return target


def _suggest(source_type: str, path: Path, **limits: float) -> dict[str, object]:
    return as_dict(suggest_config(source_type, str(path), Limits(**limits)))  # type: ignore[arg-type]


def _ids(result: dict[str, object], applied: bool) -> list[str]:
    return [s["id"] for s in result["suggestions"] if s["applied"] is applied]  # type: ignore[index, union-attr]


# Golden fixtures ---------------------------------------------------------


def test_a_vault_shaped_like_the_reference_gives_the_expected_suggestion(tmp_path: Path) -> None:
    result = _suggest("obsidian", _copy(tmp_path, "vault_reference"))
    draft = result["draft"]
    assert isinstance(draft, dict)

    assert draft["tags_folder"] == "3 - Tags"
    assert draft["main_folder"] == "6 - Main Notes"
    assert draft["include_folders"] == ["3 - Tags", "6 - Main Notes"]
    # No folder -> type mappings: each topic folder has no matching type.
    assert draft["subfolder_type_map"] == {}
    unmapped = {(f["subject"], f["reason"]) for f in result["unmapped"]}  # type: ignore[index, union-attr]
    for folder in ("Caching/", "Databases/", "Replication/", "Components/", "Messaging/", "Networking/"):
        assert (folder, "no_matching_type") in unmapped
    assert ("Templates/", "not_included") in unmapped
    assert ("Archive/", "not_included") in unmapped
    # The default relationship keywords, plus `References` -> REFERENCES.
    assert draft["rel_keywords"] == {
        "depends on": "DEPENDS_ON",
        "implements": "IMPLEMENTS",
        "references": "REFERENCES",
        "related to": "RELATES_TO",
        "see also": "RELATES_TO",
        "uses": "USES",
    }
    assert _ids(result, applied=False) == []
    assert result["sampled"] is False
    _golden("suggest_vault_reference.json", result)


def test_status_markers_stay_status_and_are_never_proposed_as_tags(tmp_path: Path) -> None:
    result = _suggest("obsidian", _copy(tmp_path, "vault_reference"))
    text = _dump(result["suggestions"])
    assert "Started" not in text and "Done" not in text
    (status,) = [f for f in result["unmapped"] if f["reason"] == "left_as_status"]  # type: ignore[union-attr, index]
    assert "`#Done`, `#Started`" in status["evidence"]


def test_a_vault_with_type_named_folders_frontmatter_and_keyword_phrasing(tmp_path: Path) -> None:
    result = _suggest("obsidian", _copy(tmp_path, "vault_typed"))
    draft = result["draft"]
    assert isinstance(draft, dict)

    assert draft["tags_folder"] == "Tags"  # named by frontmatter `tags:`
    assert draft["main_folder"] == "Notes"  # frontmatter `status:` counts as a header
    assert draft["subfolder_type_map"] == {
        "architecture": "ARCHITECTURE",
        "decisions": "DECISION",
        "glossary": "BUSINESS_TERM",
        "tasks": "TASK",
    }
    unmapped = {(f["subject"], f["reason"]) for f in result["unmapped"]}  # type: ignore[index, union-attr]
    assert ("Java/", "no_matching_type") in unmapped
    # `Owner:` before links in 3 notes is no relationship synonym.
    assert ("owner:", "no_matching_type") in unmapped
    # `Requires` in 3 notes goes in; `builds on` in 1 is an unticked suggestion.
    assert draft["rel_keywords"]["requires"] == "DEPENDS_ON"  # type: ignore[index]
    assert "builds on" not in draft["rel_keywords"]  # type: ignore[operator]
    assert _ids(result, applied=False) == ["keyword:builds on"]
    # `## Related` over links in 3 of 8 notes (38%).
    assert draft["rel_keywords"]["related"] == "RELATES_TO"  # type: ignore[index]
    _golden("suggest_vault_typed.json", result)


def test_the_bundled_word_sample(tmp_path: Path) -> None:
    folder = tmp_path / "Specs"
    folder.mkdir()
    shutil.copy(FIXTURES / "sample_specs" / "Billing spec.docx", folder / "Billing spec.docx")
    result = _suggest("docx", folder)
    draft = result["draft"]
    assert isinstance(draft, dict)

    assert draft["id_pattern"] == r"^BR[-\s]*(\d+)$"
    assert draft["id_format"] == "BR{:02d}"
    assert draft["title_from"] == "first_line"
    evidence = {s["id"]: s["evidence"] for s in result["suggestions"]}  # type: ignore[index, union-attr]
    assert evidence["id_pattern"] == "table first column like `BR1`: 2 rows in 1 document"
    _golden("suggest_docx_sample.json", result)


@pytest.mark.parametrize("fixture", ["vault_reference", "vault_typed"])
def test_the_same_vault_always_gives_the_same_bytes(tmp_path: Path, fixture: str) -> None:
    first = _dump(_suggest("obsidian", _copy(tmp_path / "a", fixture)))
    second = _dump(_suggest("obsidian", _copy(tmp_path / "b", fixture)))
    assert first == second


def test_note_order_does_not_change_the_result() -> None:
    notes = [
        NoteFile(p.relative_to(SUGGEST / "vault_typed").as_posix(), p.read_text(encoding="utf-8"))
        for p in sorted((SUGGEST / "vault_typed").rglob("*.md"))
    ]
    assert suggest_obsidian(notes) == suggest_obsidian(list(reversed(notes)))


@pytest.mark.parametrize("fixture", ["vault_reference", "vault_typed"])
def test_every_draft_is_a_valid_config_the_adapter_loads(tmp_path: Path, fixture: str) -> None:
    draft = _suggest("obsidian", _copy(tmp_path, fixture))["draft"]
    assert isinstance(draft, dict)
    validate_obsidian_config(draft)
    obsidian_config_from_dict(draft)


def test_the_word_draft_is_a_valid_rule_file(tmp_path: Path) -> None:
    folder = tmp_path / "Specs"
    shutil.copytree(FIXTURES / "sample_specs", folder)
    draft = _suggest("docx", folder)["draft"]
    assert isinstance(draft, dict)
    validate_rule_file(draft)


# Thresholds ---------------------------------------------------------------


def _vault_notes(bodies: list[str]) -> list[NoteFile]:
    notes = [NoteFile("Tags/topic.md", "")]
    for i, body in enumerate(bodies):
        notes.append(NoteFile(f"Notes/Topic/Note {i:02d}.md", f"Status: #Started\nTags: [[topic]]\n\n{body}\n"))
    return notes


def _suggestion(proposal_suggestions: tuple, suggestion_id: str):  # type: ignore[no-untyped-def, type-arg]
    return next((s for s in proposal_suggestions if s.id == suggestion_id), None)


def test_a_keyword_phrase_in_three_notes_goes_in_the_draft() -> None:
    assert KEYWORD_MIN_NOTES == 3
    bodies = [f"Extends [[Note {i + 1:02d}]] a little." if i < 3 else "Plain text." for i in range(6)]
    proposal = suggest_obsidian(_vault_notes(bodies))
    assert proposal.draft["rel_keywords"]["extends"] == "EXTENDS"
    found = _suggestion(proposal.suggestions, "keyword:extends")
    assert found.applied and found.evidence == "phrase `extends` before links in 3 notes → EXTENDS"


def test_a_keyword_phrase_in_two_notes_is_an_unticked_suggestion() -> None:
    bodies = [f"Extends [[Note {i + 1:02d}]] a little." if i < 2 else "Plain text." for i in range(6)]
    proposal = suggest_obsidian(_vault_notes(bodies))
    assert "extends" not in proposal.draft["rel_keywords"]
    found = _suggestion(proposal.suggestions, "keyword:extends")
    assert found is not None and not found.applied
    assert found.path == ("rel_keywords", "extends") and found.value == "EXTENDS"


def test_a_phrase_that_matches_no_relationship_type_is_never_a_keyword() -> None:
    bodies = [f"Reviewer: [[Note {i + 1:02d}]]" for i in range(4)]
    proposal = suggest_obsidian(_vault_notes(bodies))
    assert "reviewer" not in proposal.draft["rel_keywords"]
    assert any(f.subject == "reviewer:" and f.reason == "no_matching_type" for f in proposal.unmapped)


def _heading_bodies(with_heading: int, total: int) -> list[str]:
    return [
        f"## Sources\n- [[Note {(i + 1) % total:02d}]]" if i < with_heading else "Plain text."
        for i in range(total)
    ]


def test_a_heading_over_links_in_30_percent_of_notes_is_mapped() -> None:
    assert HEADING_MIN_SHARE == 0.30
    proposal = suggest_obsidian(_vault_notes(_heading_bodies(3, 10)))
    assert proposal.draft["rel_keywords"]["sources"] == "REFERENCES"
    found = _suggestion(proposal.suggestions, "heading:sources")
    assert found.applied
    assert found.evidence == "heading `## Sources`: links under it in 3 of 10 notes (30%) → REFERENCES"


def test_a_heading_over_links_in_under_30_percent_of_notes_is_an_unticked_suggestion() -> None:
    proposal = suggest_obsidian(_vault_notes(_heading_bodies(2, 10)))
    assert "sources" not in proposal.draft["rel_keywords"]
    found = _suggestion(proposal.suggestions, "heading:sources")
    assert found is not None and not found.applied


def test_a_common_heading_with_no_matching_type_is_reported() -> None:
    bodies = [f"## Reading list\n- [[Note {(i + 1) % 4:02d}]]" for i in range(4)]
    proposal = suggest_obsidian(_vault_notes(bodies))
    assert any(f.subject == "## Reading list" and f.reason == "no_matching_type" for f in proposal.unmapped)
    assert "reading list" not in proposal.draft["rel_keywords"]


def test_a_folder_named_after_a_type_is_mapped_and_another_is_not() -> None:
    notes = [
        NoteFile("Tags/t.md", ""),
        NoteFile("Notes/1 - Flows/Checkout.md", "Status: #Done\nTags: [[t]]\n"),
        NoteFile("Notes/Requirements/Login.md", "Status: #Done\nTags: [[t]]\n"),
        NoteFile("Notes/Python/Typing.md", "Status: #Done\nTags: [[t]]\n"),
    ]
    proposal = suggest_obsidian(notes)
    assert proposal.draft["subfolder_type_map"] == {"1 - flows": "FLOW", "requirements": "REQUIREMENT"}
    assert any(f.evidence == "`Python/`: 1 note, no matching type" for f in proposal.unmapped)


# Caps, the time limit and the folder -------------------------------------


def _numbered_vault(root: Path, notes: int) -> Path:
    (root / "Tags").mkdir(parents=True)
    (root / "Tags" / "t.md").write_text("", encoding="utf-8")
    (root / "Notes").mkdir()
    for i in range(notes):
        (root / "Notes" / f"n{i:03d}.md").write_text("Status: #Done\nTags: [[t]]\n", encoding="utf-8")
    return root


def test_the_note_cap_samples_part_of_the_vault(tmp_path: Path) -> None:
    vault = _numbered_vault(tmp_path / "v", 9)
    result = _suggest("obsidian", vault, max_notes=4)
    assert (result["sampled"], result["scanned"], result["found"]) == (True, 4, 10)


def test_a_vault_within_the_cap_is_read_whole(tmp_path: Path) -> None:
    vault = _numbered_vault(tmp_path / "v", 9)
    result = _suggest("obsidian", vault, max_notes=10)
    assert (result["sampled"], result["scanned"], result["found"]) == (False, 10, 10)


def test_the_word_file_cap_samples_part_of_the_folder(tmp_path: Path) -> None:
    for i in range(3):
        shutil.copy(FIXTURES / "sample_specs" / "Billing spec.docx", tmp_path / f"spec {i}.docx")
    result = _suggest("docx", tmp_path, max_docx=2)
    assert (result["sampled"], result["scanned"], result["found"]) == (True, 2, 3)


def test_the_time_limit_samples_part_of_the_vault(tmp_path: Path) -> None:
    vault = _numbered_vault(tmp_path / "v", 9)
    ticks = count()
    result = as_dict(suggest_config("obsidian", str(vault), Limits(seconds=3), clock=lambda: float(next(ticks))))
    # One tick to start, one per note read: notes 1-3 fit in 3 seconds.
    assert (result["sampled"], result["scanned"], result["found"]) == (True, 3, 10)


def test_a_missing_folder_raises_what_a_run_raises(tmp_path: Path) -> None:
    with pytest.raises(SourceNotFoundError):
        suggest_config("obsidian", str(tmp_path / "gone"))


def test_a_file_is_not_a_folder(tmp_path: Path) -> None:
    file = tmp_path / "note.md"
    file.write_text("x", encoding="utf-8")
    with pytest.raises(SourceUnavailableError):
        suggest_config("obsidian", str(file))


def test_an_empty_folder_raises(tmp_path: Path) -> None:
    (tmp_path / "notes.txt").write_text("not a note", encoding="utf-8")
    with pytest.raises(EmptyFolderError):
        suggest_config("obsidian", str(tmp_path))
    with pytest.raises(EmptyFolderError):
        suggest_config("docx", str(tmp_path))


def test_suggesting_writes_nothing_into_the_folder(tmp_path: Path) -> None:
    vault = _copy(tmp_path, "vault_typed")
    before = {p: p.stat().st_mtime_ns for p in vault.rglob("*")}
    suggest_config("obsidian", str(vault))
    assert {p: p.stat().st_mtime_ns for p in vault.rglob("*")} == before


# Word rules ---------------------------------------------------------------


def _doc(path: str, *tables: list[list[str]]) -> DocxTables:
    return DocxTables(path, tuple(tuple(tuple(row) for row in table) for table in tables))


def test_a_category_column_gives_unticked_category_signals() -> None:
    table = [
        ["ID", "Requirement", "Category"],
        ["REQ-1", "Export invoices nightly", "Reporting"],
        ["REQ-2", "Send totals to the ledger", "Integration"],
        ["REQ-3", "Show a monthly dashboard", "Reporting"],
    ]
    proposal = suggest_docx([_doc("spec.docx", table)])
    assert proposal.draft["id_pattern"] == r"^REQ[-\s]*(\d+)$"
    assert proposal.draft["id_format"] == "REQ{:02d}"
    unticked = [s for s in proposal.suggestions if not s.applied]
    assert [s.id for s in unticked] == ["category:integration", "category:reporting"]
    assert unticked[1].evidence.startswith("column `Category`: `Reporting` in 2 rows")
    assert unticked[1].value["pattern"] == r"\bReporting\b"
    # Not in the draft until ticked.
    assert all(not s["id"].startswith("cs-suggested") for s in proposal.draft["category_signals"])


def test_only_the_most_common_prefix_is_read_and_the_other_is_reported() -> None:
    table = [["BR01", "One"], ["BR02", "Two"], ["BR03", "Three"], ["NFR1", "Four"]]
    other = [["NFR2", "Five"], ["NFR3", "Six"]]
    proposal = suggest_docx([_doc("a.docx", table), _doc("b.docx", other)])
    assert proposal.draft["id_pattern"] == r"^BR[-\s]*(\d+)$"
    assert any(f.subject == "NFR IDs" and f.reason == "not_included" for f in proposal.unmapped)


def test_an_id_column_that_is_not_first_is_reported() -> None:
    table = [["Title", "Ref"], ["Login", "REQ-1"], ["Logout", "REQ-2"]]
    proposal = suggest_docx([_doc("a.docx", table)])
    assert proposal.draft["id_pattern"] == r"^REQ[-\s]*(\d+)$"  # the default, kept
    reasons = {(f.subject, f.reason) for f in proposal.unmapped}
    assert ("Ref", "unsupported") in reasons
    assert ("Requirement IDs", "not_found") in reasons


def test_three_digit_ids_keep_their_width() -> None:
    table = [["Req", "Text"], ["BR101", "One"], ["BR102", "Two"]]
    assert suggest_docx([_doc("a.docx", table)]).draft["id_format"] == "BR{:03d}"


def test_word_tables_are_read_from_the_files(tmp_path: Path) -> None:
    document = Document()
    table = document.add_table(rows=3, cols=3)
    for r, row in enumerate([["Key", "Statement", "Type"], ["SR-7", "Encrypt at rest", "Security"], ["SR-8", "Rotate keys", "Security"]]):
        for c, text in enumerate(row):
            table.cell(r, c).text = text
    document.save(str(tmp_path / "security.docx"))
    result = _suggest("docx", tmp_path)
    assert result["draft"]["id_pattern"] == r"^SR[-\s]*(\d+)$"  # type: ignore[index]
    assert _ids(result, applied=False) == ["category:security"]
