"""Word documents kept between previews (#222): never stale, within a limit, and
the same results as reading them again."""

from __future__ import annotations

import json
import os
from io import BytesIO
from pathlib import Path
from typing import Any

import pytest
from docx import Document as DocxDocument
from fastapi.testclient import TestClient

from app.main import create_app, preview_cache_bytes_from_env
from app.pipeline.sources import docx as adapter_module
from app.pipeline.sources.kept import KeptReadings

FIXTURES = Path(__file__).parent / "fixtures"

RULES: dict[str, Any] = {
    "name": "Invented",
    "node_label": "REQUIREMENT",
    "id_pattern": r"^BR-\d+$",
    "layouts": [
        {"id": "ly-table", "name": "Tables", "kind": "table", "id_headers": ["ID"]},
        {"id": "ly-lines", "name": "Lines", "kind": "paragraph"},
    ],
}


def _spec(*lines: str) -> bytes:
    document = DocxDocument()
    for line in lines:
        document.add_paragraph(line)
    out = BytesIO()
    document.save(out)
    return out.getvalue()


@pytest.fixture
def opened(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """One entry for each Word file opened."""
    calls: list[int] = []

    def counting(source: Any) -> Any:
        calls.append(1)
        return DocxDocument(source)

    monkeypatch.setattr(adapter_module, "DocxDocument", counting)
    return calls


def _client(tmp_path: Path, env: dict[str, str] | None = None) -> TestClient:
    app = create_app(db_path=":memory:", configs_dir=str(tmp_path / "configs"), plugin_dirs=[], env=env or {})
    return TestClient(app)


def _preview(client: TestClient, folder: Path, data: dict[str, Any] = RULES, **form: str) -> dict[str, Any]:
    response = client.post(
        "/api/configs/preview",
        data={"source_type": "docx", "data": json.dumps(data), "source_path": str(folder), **form},
    )
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


def _names(body: dict[str, Any]) -> list[str]:
    return [entity["name"] for entity in body["entities"]]


def _folder(tmp_path: Path, **documents: bytes) -> Path:
    folder = tmp_path / "specs"
    folder.mkdir()
    for name, content in documents.items():
        (folder / f"{name}.docx").write_bytes(content)
    return folder


def test_a_second_preview_opens_nothing_and_says_the_same(tmp_path: Path, opened: list[int]) -> None:
    folder = _folder(tmp_path, a=_spec("BR-1 Log in"), b=_spec("BR-2 Log out", "BR-3.1 Leave"))
    client = _client(tmp_path)

    first = _preview(client, folder)
    assert len(opened) == 2
    assert _preview(client, folder) == first
    assert len(opened) == 2


def test_a_change_to_the_rules_is_applied_to_what_is_kept(tmp_path: Path, opened: list[int]) -> None:
    folder = _folder(tmp_path, a=_spec("BR-1 Log in", "FR-1 Log out"))
    client = _client(tmp_path)
    assert _names(_preview(client, folder)) == ["Log in"]

    wider = {**RULES, "id_pattern": r"^(?:BR|FR)-\d+$"}
    assert _names(_preview(client, folder, wider)) == ["Log in", "Log out"]
    assert len(opened) == 1


def test_a_file_replaced_with_one_of_the_same_size_and_time_is_read_again(tmp_path: Path) -> None:
    old, new = _spec("BR-1 Log in"), _spec("BR-1 Sign up")
    # Bytes after a zip's directory are ignored, which makes the two one size.
    size = max(len(old), len(new))
    old, new = old.ljust(size, b"\0"), new.ljust(size, b"\0")
    folder = _folder(tmp_path, a=old)
    client = _client(tmp_path)
    assert _names(_preview(client, folder)) == ["Log in"]

    path = folder / "a.docx"
    before = path.stat()
    path.write_bytes(new)
    os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
    assert (path.stat().st_size, path.stat().st_mtime_ns) == (before.st_size, before.st_mtime_ns)

    assert _names(_preview(client, folder)) == ["Sign up"]


def test_a_removed_file_is_gone_from_the_next_preview(tmp_path: Path) -> None:
    folder = _folder(tmp_path, a=_spec("BR-1 Log in"), b=_spec("BR-2 Log out"))
    client = _client(tmp_path)
    assert _preview(client, folder)["folder"]["entity_counts"] == {"REQUIREMENT": 2}

    (folder / "b.docx").unlink()
    after = _preview(client, folder)["folder"]
    assert after["documents"] == ["a.docx"]
    assert after["entity_counts"] == {"REQUIREMENT": 1}


def test_an_unreadable_file_is_tried_each_time_and_previews_as_before(tmp_path: Path, opened: list[int]) -> None:
    folder = _folder(tmp_path, a=_spec("BR-1 Log in"), broken=b"not a Word document")
    client = _client(tmp_path)

    first = _preview(client, folder)
    assert _preview(client, folder) == first
    assert first["folder"]["entity_counts"] == {"REQUIREMENT": 1}
    assert len(opened) == 3  # the good one once, the broken one twice


def test_picking_cells_uses_what_a_preview_read(tmp_path: Path, opened: list[int]) -> None:
    document = DocxDocument()
    table = document.add_table(rows=2, cols=2)
    for row, texts in enumerate((("ID", "Requirement"), ("BR-1", "Log in"))):
        for column, text in enumerate(texts):
            table.cell(row, column).text = text
    out = BytesIO()
    document.save(out)
    folder = _folder(tmp_path, a=out.getvalue())
    client = _client(tmp_path)
    _preview(client, folder)

    response = client.post(
        "/api/configs/correct/table",
        json={"source_path": str(folder), "data": RULES, "document": "a.docx", "table": 1},
    )
    assert response.status_code == 200, response.text
    assert [cell["text"] for cell in response.json()["rows"][1]["cells"]] == ["BR-1", "Log in"]
    assert len(opened) == 1


def test_a_run_keeps_nothing() -> None:
    assert adapter_module.DocxSourceAdapter.kept is None


def _fixtures_and_awkward_tables(tmp_path: Path) -> list[Path]:
    """The repo's documents, and tables with spacer columns and merged cells."""
    document = DocxDocument()
    table = document.add_table(rows=4, cols=4)
    for row, texts in enumerate((("", "Area", "Ref", "Text"), ("", "Desk", "BR-1", "Log in"), ("", "", "", ""))):
        for column, text in enumerate(texts):
            table.cell(row, column).text = text
    table.cell(3, 1).merge(table.cell(3, 3)).text = "BR-2 applies"
    table.cell(1, 1).merge(table.cell(2, 1))
    path = tmp_path / "awkward.docx"
    document.save(str(path))
    found = [*FIXTURES.glob("docs/*.docx"), *FIXTURES.glob("word_specs/tuning/*.docx")]
    assert found
    return [path, *found]


def test_the_grid_kept_is_the_one_python_docx_lists(tmp_path: Path) -> None:
    for path in _fixtures_and_awkward_tables(tmp_path):
        parsed = adapter_module.parse(DocxDocument(str(path)))
        kept = [part.grid() for part in parsed.body if isinstance(part, adapter_module.Tabled)]
        listed = [
            [[cell.text.strip() for cell in row.cells] for row in table.rows]
            for table in DocxDocument(str(path)).tables
        ]
        assert kept == listed, path.name


def test_nothing_kept_refers_to_the_files_xml(tmp_path: Path) -> None:
    for path in _fixtures_and_awkward_tables(tmp_path):
        parsed = adapter_module.parse(DocxDocument(str(path)))
        for part in parsed.body:
            if isinstance(part, adapter_module.Tabled):
                assert {type(key) for row in part.rows for key in row.keys} <= {object}, path.name
        assert adapter_module.size_of(parsed) > 0


def test_the_least_recently_used_goes_when_full() -> None:
    kept: KeptReadings[str] = KeptReadings(10)
    first = kept.session()
    first.put("a", "A", 4)
    first.put("b", "B", 4)
    second = kept.session()
    assert second.get("a") == "A"

    second.put("c", "C", 4)

    assert [second.get(key) for key in "abc"] == ["A", None, "C"]
    assert kept.size == 8


def test_a_request_never_pushes_out_what_it_used() -> None:
    """Or a folder over the limit would find none of itself the next time."""
    kept: KeptReadings[str] = KeptReadings(10)
    for _ in range(3):
        session = kept.session()
        found = []
        for key in "abcd":
            found.append(session.get(key))
            session.put(key, key.upper(), 4)
    assert found == ["A", "B", None, None]

    other = kept.session()
    other.put("z", "Z", 8)
    assert other.get("z") == "Z" and kept.size == 8


def test_what_is_larger_than_the_limit_is_not_kept() -> None:
    kept: KeptReadings[str] = KeptReadings(10)
    session = kept.session()
    session.put("a", "A", 4)
    kept.session().put("huge", "H", 11)
    assert kept.session().get("huge") is None
    assert kept.session().get("a") == "A"


def test_the_limit_is_a_setting() -> None:
    assert preview_cache_bytes_from_env({}) == 150_000_000
    assert preview_cache_bytes_from_env({"KNOTLORE_PREVIEW_CACHE_MB": ""}) == 150_000_000
    assert preview_cache_bytes_from_env({"KNOTLORE_PREVIEW_CACHE_MB": "50"}) == 50_000_000
    with pytest.raises(ValueError):
        preview_cache_bytes_from_env({"KNOTLORE_PREVIEW_CACHE_MB": "lots"})


def test_a_preview_lists_and_hashes_the_folder_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    folder = _folder(tmp_path, a=_spec("BR-1 Log in"))
    listed: list[str] = []
    discover = adapter_module.DocxSourceAdapter.discover

    def counting(self: adapter_module.DocxSourceAdapter, source_path: str) -> Any:
        listed.append(source_path)
        return discover(self, source_path)

    monkeypatch.setattr(adapter_module.DocxSourceAdapter, "discover", counting)
    _preview(_client(tmp_path), folder)
    assert len(listed) == 1
