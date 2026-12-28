"""The test set of varied Word specs and its scorer (#180).

`fixtures/word_specs/README.md` says what is in the set and what a score means.
"""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from app.pipeline.rules.schema import rule_file_from_dict
from fixtures.word_specs.build import SETS, build
from word_specs_scorer import (
    SET_NAMES,
    WORD_SPECS,
    Requirement,
    Score,
    extract,
    id_key,
    load_expected,
    main,
    score,
    total,
)


def _parts(path: Path) -> list[tuple[str, bytes]]:
    # Unzipped, because the compressed bytes differ between zlib builds.
    with zipfile.ZipFile(path) as archive:
        return [(name, archive.read(name)) for name in archive.namelist()]


def test_the_committed_files_are_what_the_script_writes(tmp_path: Path) -> None:
    build(tmp_path)
    for set_name in SET_NAMES:
        expected = f"{set_name}.expected.json"
        assert (tmp_path / expected).read_text("utf-8") == (WORD_SPECS / expected).read_text("utf-8")
        written = sorted(p.relative_to(tmp_path) for p in (tmp_path / set_name).rglob("*.docx"))
        committed = sorted(p.relative_to(WORD_SPECS) for p in (WORD_SPECS / set_name).rglob("*.docx"))
        assert written == committed
        for path in written:
            assert _parts(tmp_path / path) == _parts(WORD_SPECS / path), f"{path} differs; rebuild the set"


def test_a_third_is_kept_aside_and_every_layout_is_in_both_sets() -> None:
    tuning, held_out = (load_expected(name) for name in SET_NAMES)
    assert len(held_out) >= (len(tuning) + len(held_out)) / 3
    assert {d["layout"] for d in tuning.values()} == {d["layout"] for d in held_out.values()}
    mixed = {d["layout"] for path, d in tuning.items() if path.startswith("mixed_folder/")}
    assert len(mixed - {"no-requirements"}) >= 5
    assert {d["language"] for d in tuning.values()} != {"en"}
    for documents in (tuning, held_out):
        for path, document in documents.items():
            assert bool(document["requirements"]) == (document["layout"] != "no-requirements"), path


def test_word_numbered_requirements_are_expected_under_the_numbers_word_shows() -> None:
    document = load_expected("tuning")["Swimming pool operations.docx"]
    assert [r["id"] for r in document["requirements"]] == ["1.1", "1.2", "1.3", "2.1", "2.2", "2.2.1", "2.2.2"]


@pytest.mark.parametrize("set_name", SET_NAMES)
def test_no_document_expects_one_requirement_twice(set_name: str) -> None:
    assert len({spec.path for spec in SETS[set_name]}) == len(SETS[set_name])
    for path, document in load_expected(set_name).items():
        keys = [id_key(r["id"]) for r in document["requirements"]]
        assert len(keys) == len(set(keys)), path


def test_hand_written_rules_read_a_one_layout_file_exactly() -> None:
    """The expected results agree with the adapter where it can read a layout."""
    rules = rule_file_from_dict(
        {"name": "BR", "node_label": "REQUIREMENT", "id_pattern": r"^BR(\d+)$", "id_format": "BR{:02d}"}
    )
    documents = load_expected("tuning")
    path = "mixed_folder/lending/Library lending rules.docx"
    read = [r for r in extract(WORD_SPECS / "tuning", rules) if r.document == path]
    assert score(read, {path: documents[path]})["id-first"] == Score(expected=5, found=5, extracted=5, wrong_text=0)


@pytest.mark.parametrize(
    ("left", "right", "same"),
    [
        ("BR01", "br-1", True),
        ("FR_002", "FR 2", True),
        ("3.2.1", "3.2.1", True),
        ("3.2.1", "32.1", False),
        ("FR-1", "NFR-1", False),
    ],
)
def test_ids_match_however_they_are_spelt(left: str, right: str, same: bool) -> None:
    assert (id_key(left) == id_key(right)) is same


def _documents(**layouts: tuple[str, list[tuple[str, str]]]) -> dict[str, object]:
    return {
        path: {"layout": layout, "requirements": [{"id": i, "text": t} for i, t in requirements]}
        for path, (layout, requirements) in layouts.items()
    }


def test_the_score_counts_found_wrong_and_wrong_text_per_layout() -> None:
    documents = _documents(
        a=("table", [("BR-1", "One line.\nTwo."), ("BR-2", "Second."), ("BR-3", "Third.")]),
        b=("headings", [("BR-1", "Heading.")]),
        c=("none", []),
    )
    scores = score(
        [
            Requirement("a", "BR01", "One line. Two."),  # found; white space aside, the text is right
            Requirement("a", "BR02", "Sales"),  # found, wrong text
            Requirement("a", "BR99", "Invented."),  # wrong
            Requirement("c", "BR01", "A part number."),  # wrong: that document defines nothing
        ],
        documents,
    )
    assert scores["table"] == Score(expected=3, found=2, extracted=3, wrong_text=1)
    assert scores["headings"] == Score(expected=1)
    assert scores["none"] == Score(extracted=1)
    assert total(scores.values()) == Score(expected=4, found=2, extracted=4, wrong_text=1)
    assert scores["table"].found_share == pytest.approx(2 / 3)
    assert scores["table"].wrong == 1
    assert scores["table"].wrong_text_share == 0.5
    assert scores["none"].found_share is None
    assert scores["none"].wrong_share == 1.0
    assert scores["headings"].wrong_share == 0.0


def test_the_last_row_under_an_id_is_judged_and_a_second_spelling_is_wrong() -> None:
    documents = _documents(a=("table", [("BR-1", "The requirement.")]))
    overwritten = [Requirement("a", "BR01", "The requirement."), Requirement("a", "BR01", "TC-04")]
    assert score(overwritten, documents)["table"] == Score(expected=1, found=1, extracted=1, wrong_text=1)
    twice = [Requirement("a", "BR01", "The requirement."), Requirement("a", "BR-1", "The requirement.")]
    assert score(twice, documents)["table"] == Score(expected=1, found=1, extracted=2)


def test_a_requirement_from_outside_the_set_is_an_error() -> None:
    with pytest.raises(ValueError, match="not a document of this set"):
        score([Requirement("elsewhere.docx", "BR01", "")], _documents(a=("table", [])))


@pytest.mark.parametrize("arguments", [[], ["--by-layout"]])
def test_the_baseline_can_be_measured(arguments: list[str], capsys: pytest.CaptureFixture[str]) -> None:
    main(arguments)
    out = capsys.readouterr().out
    assert "Set `tuning`" in out and "| **all** | 88 |" in out
