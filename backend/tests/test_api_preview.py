"""The preview endpoint (spec §4.1 design test, ticket #9): exercised
through `app.main.create_app` the same way `test_api_configs.py`/
`test_api_jobs.py` are, pointed at the real fixture set under
`tests/fixtures` (the same fixtures the golden-parity gate uses) since a
named-fixture preview needs real discoverable documents, not fakes.
"""

from __future__ import annotations

import json
import shutil
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

import pytest
import yaml
from fastapi.testclient import TestClient

from app.jobs.store import SourceKeyStore, connect
from app.main import create_app
from app.pipeline.core import Pipeline
from app.pipeline.registry import CONFIG_FROM_DICT, SINKS, SOURCES
from app.pipeline.sinks.dryrun import DryRunSink
from app.pipeline.sources.azure_devops.adapter import fixture_source_path
from fakes_jobs import RecordingSink

FIXTURES_DIR = Path(__file__).parent / "fixtures"


@contextmanager
def _client(
    configs_dir: str,
    fixtures_dir: str = str(FIXTURES_DIR),
    sinks: dict[str, object] = SINKS,
    db_path: str = ":memory:",
) -> Iterator[TestClient]:
    app = create_app(
        db_path=db_path,
        configs_dir=configs_dir,
        fixtures_dir=fixtures_dir,
        sources=SOURCES,
        sinks=sinks,  # type: ignore[arg-type]
    )
    with TestClient(app) as client:
        yield client


def _copy_docx_config(configs_dir: Path) -> None:
    shutil.copy(FIXTURES_DIR / "br_requirements.yml", configs_dir / "br_requirements.yml")


def _copy_obsidian_config(configs_dir: Path) -> None:
    shutil.copy(FIXTURES_DIR / "obsidian_config.yml", configs_dir / "obsidian_config.yml")


def _copy_azure_devops_config(configs_dir: Path) -> None:
    shutil.copy(FIXTURES_DIR / "azure_devops_config.yml", configs_dir / "azure_devops_config.yml")


def _poll_until_terminal(client: TestClient, job_id: str, timeout: float = 5.0) -> dict:
    import time

    deadline = time.monotonic() + timeout
    while True:
        body = client.get(f"/api/jobs/{job_id}").json()
        if body["status"] in ("completed", "failed", "cancelled"):
            return body
        if time.monotonic() > deadline:
            raise AssertionError(f"job {job_id} never reached a terminal status: {body}")
        time.sleep(0.02)


def test_preview_against_a_docx_fixture_returns_extracted_entities(tmp_path):
    _copy_docx_config(tmp_path)

    with _client(str(tmp_path)) as client:
        resp = client.post(
            "/api/configs/br_requirements/preview", data={"fixture_id": "with_tables.docx"}
        )

    assert resp.status_code == 200
    body = resp.json()
    assert body["doc_id"]
    assert len(body["entities"]) == 2
    assert all(e["type"] == "REQUIREMENT" for e in body["entities"])


def test_preview_against_an_obsidian_fixture_resolves_wikilinks_across_the_vault(tmp_path):
    # Proves preview runs discovery over the *whole* vault, not an isolated
    # copy of just the target note -- if it only saw "Fix Login Bug.md" in
    # isolation, both wikilinks below would dangle instead of resolving.
    _copy_obsidian_config(tmp_path)

    with _client(str(tmp_path)) as client:
        resp = client.post(
            "/api/configs/obsidian_config/preview",
            data={"fixture_id": "Project/Tasks/Fix Login Bug.md"},
        )

    assert resp.status_code == 200
    body = resp.json()
    assert len(body["entities"]) == 1
    assert body["entities"][0]["name"] == "Fix Login Bug"
    assert len(body["relationships"]) == 2  # Auth Service + API Gateway; Ghost Note dangles
    assert all(r["origin"] == "explicit" for r in body["relationships"])


def test_preview_rejects_unknown_fixture_id(tmp_path):
    _copy_docx_config(tmp_path)

    with _client(str(tmp_path)) as client:
        resp = client.post(
            "/api/configs/br_requirements/preview", data={"fixture_id": "does-not-exist.docx"}
        )

    assert resp.status_code == 404


def test_preview_404s_for_unknown_config(tmp_path):
    with _client(str(tmp_path)) as client:
        resp = client.post("/api/configs/does-not-exist/preview", data={"fixture_id": "x"})

    assert resp.status_code == 404


def test_preview_rejects_neither_fixture_nor_upload(tmp_path):
    _copy_docx_config(tmp_path)

    with _client(str(tmp_path)) as client:
        resp = client.post("/api/configs/br_requirements/preview")

    assert resp.status_code == 422


def test_preview_rejects_both_fixture_and_upload(tmp_path):
    _copy_docx_config(tmp_path)
    content = (FIXTURES_DIR / "docs" / "with_tables.docx").read_bytes()

    with _client(str(tmp_path)) as client:
        resp = client.post(
            "/api/configs/br_requirements/preview",
            data={"fixture_id": "with_tables.docx"},
            files={"sample": ("upload.docx", content, "application/octet-stream")},
        )

    assert resp.status_code == 422


def test_preview_accepts_an_uploaded_one_off_sample_document(tmp_path):
    _copy_docx_config(tmp_path)
    content = (FIXTURES_DIR / "docs" / "with_tables.docx").read_bytes()

    with _client(str(tmp_path)) as client:
        resp = client.post(
            "/api/configs/br_requirements/preview",
            files={"sample": ("one_off_sample.docx", content, "application/octet-stream")},
        )

    assert resp.status_code == 200
    body = resp.json()
    assert len(body["entities"]) == 2
    assert all(e["type"] == "REQUIREMENT" for e in body["entities"])


def test_preview_writes_nothing_anywhere_no_sink_other_than_dryrun_is_ever_touched(tmp_path):
    # A `neo4j`/`chroma` sink is never even instantiated for a preview run
    # -- DryRunSink is hardcoded as the only sink `_run_dryrun_for_doc`
    # constructs -- so there is no write path to assert against; this test
    # documents that guarantee by using a `sinks` registry preview never
    # consults, proving nothing outside `DryRunSink` is reachable.
    _copy_docx_config(tmp_path)

    def _boom() -> object:
        raise AssertionError("preview must never touch any sink but its own DryRunSink")

    with _client(str(tmp_path), sinks={"neo4j": _boom}) as client:  # type: ignore[dict-item]
        resp = client.post(
            "/api/configs/br_requirements/preview", data={"fixture_id": "with_tables.docx"}
        )

    assert resp.status_code == 200


def test_preview_matches_a_real_job_for_the_same_doc_and_config(tmp_path):
    # The ticket's acceptance criterion (spec §4.1 design test): run the
    # identical doc+config through a real job -- recorded by a sink that's
    # deliberately *not* preview's own `DryRunSink` class, so this doesn't
    # just compare `DryRunSink` against itself -- and through preview, and
    # assert the two extractions are identical on every field the client
    # actually observes.
    _copy_docx_config(tmp_path)
    shared_sink = RecordingSink()

    db_path = str(tmp_path / "db.sqlite3")
    with _client(str(tmp_path), sinks={"recording": lambda: shared_sink}, db_path=db_path) as client:
        instance_resp = client.post(
            "/api/instances",
            json={
                "source_type": "docx",
                "source_path": str(FIXTURES_DIR / "docs"),
                "sinks": ["recording"],
            },
        )
        assert instance_resp.status_code == 201, instance_resp.text
        instance_id = instance_resp.json()["instance_id"]
        # Preview's ids are unkeyed. A new Instance gets its own source key, so
        # only one from before keys writes the very same ids (ADR-0044).
        SourceKeyStore(connect(db_path)).assign(instance_id, "docx", str(FIXTURES_DIR / "docs"), "")

        job_resp = client.post(
            "/api/jobs",
            json={
                "instance_id": instance_id,
                "config_id": "br_requirements",
            },
        )
        assert job_resp.status_code == 201
        _poll_until_terminal(client, job_resp.json()["job_id"])

        preview_resp = client.post(
            "/api/configs/br_requirements/preview", data={"fixture_id": "with_tables.docx"}
        )

    assert preview_resp.status_code == 200
    preview_body = preview_resp.json()

    job_result_for_doc = dict(shared_sink.writes)[preview_body["doc_id"]]
    assert preview_body["content_hash"] == job_result_for_doc.content_hash
    assert {(e["id"], e["type"], e["name"], e["origin"], e["rule_id"]) for e in preview_body["entities"]} == {
        (e.id, e.type, e.name, e.origin, e.rule_id) for e in job_result_for_doc.entities
    }
    assert {
        (r["from_id"], r["to_id"], r["type"], r["origin"], r["rule_id"]) for r in preview_body["relationships"]
    } == {(r.from_id, r.to_id, r.type, r.origin, r.rule_id) for r in job_result_for_doc.relationships}


# --- unsaved edits (#11): the Rules page previews what's in its form -------


def test_preview_uses_unsaved_config_data_and_leaves_the_saved_file_alone(tmp_path):
    _copy_docx_config(tmp_path)
    saved_bytes = (tmp_path / "br_requirements.yml").read_bytes()
    edited = yaml.safe_load(saved_bytes)
    edited["id_pattern"] = r"^NO-SUCH-ID-\d+$"  # matches nothing in the fixture

    with _client(str(tmp_path)) as client:
        resp = client.post(
            "/api/configs/br_requirements/preview",
            data={"fixture_id": "with_tables.docx", "data": json.dumps(edited)},
        )

    assert resp.status_code == 200
    assert resp.json()["entities"] == []
    assert (tmp_path / "br_requirements.yml").read_bytes() == saved_bytes


def test_preview_rejects_unsaved_data_that_violates_the_schema(tmp_path):
    _copy_docx_config(tmp_path)
    edited = yaml.safe_load((tmp_path / "br_requirements.yml").read_text(encoding="utf-8"))
    del edited["id_pattern"]

    with _client(str(tmp_path)) as client:
        resp = client.post(
            "/api/configs/br_requirements/preview",
            data={"fixture_id": "with_tables.docx", "data": json.dumps(edited)},
        )

    assert resp.status_code == 422
    errors = resp.json()["detail"]["errors"]
    assert errors and all({"path", "message"} <= e.keys() for e in errors)
    assert any("id_pattern" in e["message"] for e in errors)


def test_preview_rejects_unsaved_data_that_isnt_json(tmp_path):
    _copy_docx_config(tmp_path)

    with _client(str(tmp_path)) as client:
        resp = client.post(
            "/api/configs/br_requirements/preview",
            data={"fixture_id": "with_tables.docx", "data": "{not json"},
        )

    assert resp.status_code == 422
    assert resp.json()["detail"]["errors"][0]["path"] == ""


def test_preview_rejects_unsaved_data_that_isnt_a_json_object(tmp_path):
    _copy_docx_config(tmp_path)

    with _client(str(tmp_path)) as client:
        resp = client.post(
            "/api/configs/br_requirements/preview",
            data={"fixture_id": "with_tables.docx", "data": "[1, 2]"},
        )

    assert resp.status_code == 422
    assert resp.json()["detail"]["errors"][0]["path"] == ""


# --- samples (#11): what the Rules page's sample selector offers -----------


def test_samples_lists_the_docx_fixtures_and_allows_uploads(tmp_path):
    _copy_docx_config(tmp_path)

    with _client(str(tmp_path)) as client:
        resp = client.get("/api/configs/br_requirements/samples")

    assert resp.status_code == 200
    assert resp.json() == {
        "source_type": "docx",
        "fixtures": ["plain_prose.docx", "with_tables.docx", "zero_extraction.docx"],
        "accepts_upload": True,
    }


def test_samples_lists_only_the_obsidian_notes_the_config_would_ingest(tmp_path):
    config = yaml.safe_load((FIXTURES_DIR / "obsidian_config.yml").read_text(encoding="utf-8"))
    config["include_folders"] = ["Project/Tasks"]
    (tmp_path / "obsidian_config.yml").write_text(yaml.safe_dump(config), encoding="utf-8")

    with _client(str(tmp_path)) as client:
        body = client.get("/api/configs/obsidian_config/samples").json()
        previews = [
            client.post("/api/configs/obsidian_config/preview", data={"fixture_id": f})
            for f in body["fixtures"]
        ]

    assert [p.status_code for p in previews] == [200] * len(body["fixtures"])
    # The adapter's own discovery decides: the included folder, plus the
    # tags folder, which Obsidian discovery always reads.
    assert body == {
        "source_type": "obsidian",
        "fixtures": [
            "Project/Tasks/Fix Login Bug.md",
            "Project/Tasks/Migrate Database.md",
            "Tags/backend.md",
            "Tags/urgent.md",
        ],
        "accepts_upload": True,
    }


def test_samples_lists_azure_devops_work_items_and_each_one_previews(tmp_path):
    _copy_azure_devops_config(tmp_path)

    with _client(str(tmp_path)) as client:
        body = client.get("/api/configs/azure_devops_config/samples").json()
        previews = [
            client.post("/api/configs/azure_devops_config/preview", data={"fixture_id": f})
            for f in body["fixtures"]
        ]

    # Work items only: changesets are pulled in through them, not sampled.
    assert body == {"source_type": "azure_devops", "fixtures": ["100", "101", "102"], "accepts_upload": False}
    assert [p.status_code for p in previews] == [200, 200, 200]


# --- Azure DevOps: a work item sample covers its changesets (#74) -----------


def _ingested(*doc_suffixes: str) -> tuple[set[str], set[tuple[str, str, str]]]:
    """Entity ids and (from, type, to) edges a full ingestion run of the
    fixture project writes for the named documents (`wi:<id>`, `cs:<n>`)."""
    data = yaml.safe_load((FIXTURES_DIR / "azure_devops_config.yml").read_text(encoding="utf-8"))
    config = CONFIG_FROM_DICT["azure_devops"](data)
    sink = DryRunSink()
    Pipeline().run(
        source=SOURCES["azure_devops"][0](config),
        source_path=fixture_source_path(FIXTURES_DIR / "azure_devops"),
        sinks=[sink],
        config=config,
        progress=lambda doc_id, fraction: None,
    )
    results = [r for doc_id, r in sink.results.items() if doc_id.endswith(doc_suffixes)]
    assert len(results) == len(doc_suffixes)
    return (
        {e.id for r in results for e in r.entities},
        {(x.from_id, x.type, x.to_id) for r in results for x in r.relationships},
    )


@pytest.mark.parametrize(
    ("work_item", "docs"),
    [
        ("100", (":wi:100",)),
        ("101", (":wi:101", ":cs:2001")),
        ("102", (":wi:102", ":cs:2001", ":cs:2002")),
    ],
)
def test_work_item_preview_matches_what_ingestion_writes_for_it(tmp_path, work_item, docs):
    _copy_azure_devops_config(tmp_path)

    with _client(str(tmp_path)) as client:
        body = client.post(
            "/api/configs/azure_devops_config/preview", data={"fixture_id": work_item}
        ).json()

    entity_ids = [e["id"] for e in body["entities"]]
    edges = [(r["from_id"], r["type"], r["to_id"]) for r in body["relationships"]]
    assert (set(entity_ids), set(edges)) == _ingested(*docs)
    # A file named by both the attached diff and a changeset appears once.
    assert len(entity_ids) == len(set(entity_ids))
    assert len(edges) == len(set(edges))
    assert body["doc_id"].endswith(f":wi:{work_item}")


def test_work_item_preview_fails_when_a_linked_changeset_cannot_be_read(tmp_path):
    _copy_azure_devops_config(tmp_path)
    fixtures = tmp_path / "fixtures"
    shutil.copytree(FIXTURES_DIR / "azure_devops", fixtures / "azure_devops")
    (fixtures / "azure_devops" / "changesets" / "2001.json").unlink()

    with _client(str(tmp_path), fixtures_dir=str(fixtures)) as client:
        resp = client.post("/api/configs/azure_devops_config/preview", data={"fixture_id": "101"})

    assert resp.status_code == 422
    assert "2001" in resp.json()["detail"]


def test_samples_404s_for_unknown_config(tmp_path):
    with _client(str(tmp_path)) as client:
        resp = client.get("/api/configs/does-not-exist/samples")

    assert resp.status_code == 404


def test_samples_is_empty_when_the_source_type_has_no_fixtures(tmp_path):
    configs_dir = tmp_path / "configs"
    configs_dir.mkdir()
    _copy_docx_config(configs_dir)

    with _client(str(configs_dir), fixtures_dir=str(tmp_path / "no-fixtures")) as client:
        resp = client.get("/api/configs/br_requirements/samples")

    assert resp.status_code == 200
    assert resp.json()["fixtures"] == []


# --- display names for relationship endpoints (#76) --------------------------


def test_preview_names_relationship_endpoints_the_sample_did_not_produce(tmp_path):
    # Both link targets are other notes: they aren't among the preview's
    # entities, so their names can only come with the relationship.
    _copy_obsidian_config(tmp_path)

    with _client(str(tmp_path)) as client:
        body = client.post(
            "/api/configs/obsidian_config/preview",
            data={"fixture_id": "Project/Architecture/API Gateway.md"},
        ).json()

    assert {e["name"] for e in body["entities"]} == {"API Gateway"}
    assert {(r["from_name"], r["to_name"]) for r in body["relationships"]} == {
        ("API Gateway", "Auth Service"),
        ("API Gateway", "User Database"),
    }
