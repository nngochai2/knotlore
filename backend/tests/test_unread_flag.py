"""Whether a Word document's last reading left something unread (#213): what
the source's page marks. Apart from the document's other warnings, and unknown
for what was read before it was recorded."""

from __future__ import annotations

from pathlib import Path

import yaml
from docx import Document
from test_api_uploads import RULES, Server

from app.jobs.store import connect


def layout_rules() -> str:
    rules = yaml.safe_load(RULES)
    rules["id_pattern"] = r"^BR-(\d+)$"
    rules["layouts"] = [{"id": "tables", "name": "Tables", "kind": "table"}]
    return yaml.safe_dump(rules)


def docx_bytes(tmp: Path, rows: list[tuple[str, str]], paragraph: str = "") -> bytes:
    document = Document()
    table = document.add_table(rows=0, cols=2)
    for row in rows:
        cells = table.add_row().cells
        cells[0].text, cells[1].text = row
    if paragraph:
        document.add_paragraph(paragraph)
    path = tmp / "made.docx"
    document.save(str(path))
    return path.read_bytes()


def listed(server: Server, source: str, **params: str) -> dict:
    return server.client.get(f"/api/instances/{source}/documents", params=params).json()


def test_only_a_document_with_something_unread_is_marked(tmp_path):
    server = Server(tmp_path)
    with server.running():
        (server.configs / "rules.yml").write_text(layout_rules(), encoding="utf-8")
        source = server.create()
        server.upload(source, "clean.docx", docx_bytes(tmp_path, [("BR-001", "One owner.")]))
        server.upload(source, "textless.docx", docx_bytes(tmp_path, [("BR-002", "")]))
        server.upload(
            source, "missed.docx", docx_bytes(tmp_path, [("BR-003", "Kept.")], "BR-004 A hold lasts a day.")
        )
        server.run(source)
        jobs = server.settle(source)
        body = listed(server, source)
        marked = listed(server, source, state="unread")

    by_name = {d["label"]: d for d in body["documents"]}
    assert {name: d["unread"] for name, d in by_name.items()} == {
        "clean.docx": False,
        "textless.docx": False,
        "missed.docx": True,
    }
    # Another kind of warning, so the two are told apart.
    assert by_name["textless.docx"]["state"] == "warning"
    assert body["counts"]["unread"] == 1
    assert [d["label"] for d in marked["documents"]] == ["missed.docx"]
    assert {s["label"]: s["unread"] for s in jobs[0]["doc_statuses"]}["missed.docx"] is True


def test_rules_without_layouts_never_say_nothing_was_missed(tmp_path):
    server = Server(tmp_path)
    with server.running():
        source = server.create()
        server.upload(source, "a.docx")
        server.run(source)
        server.settle(source)

        [document] = listed(server, source)["documents"]

    assert document["unread"] is None


def test_what_was_read_before_the_upgrade_has_no_value(tmp_path):
    server = Server(tmp_path)
    with server.running():
        (server.configs / "rules.yml").write_text(layout_rules(), encoding="utf-8")
        source = server.create()
        server.upload(source, "a.docx")
        server.run(source)
        server.settle(source)
    conn = connect(str(tmp_path / "db.sqlite3"))
    conn.execute("ALTER TABLE doc_states DROP COLUMN unread")
    conn.commit()
    conn.close()

    with server.running():
        [document] = listed(server, source)["documents"]

    assert (document["state"], document["unread"]) == ("read", None)
