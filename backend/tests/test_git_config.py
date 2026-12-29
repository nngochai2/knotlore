"""The Git source's config, and what the Configs, Instances and preview APIs and
the CLI do with it (#30)."""

from __future__ import annotations

import json
import sys
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

import pytest
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator, ValidationError

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

import cli
from app.db.neo4j_client import get_driver
from app.configs.store import ConfigsStore, detect_source_type
from app.configs.templates import CONFIG_TEMPLATES, rule_count
from app.jobs.store import auto_instance_name
from app.main import create_app
from app.pipeline.sources.git.config import GIT_CONFIG_SCHEMA, git_config_from_dict, load_git_config
from fixtures.git_repo import billing_repository

# ADR-0048's sample.
SAMPLE = r"""
name: Billing repository
code_roots:
  - name: billing             # the Azure DevOps source's name, to share file nodes
    prefixes: ['']            # folders in the repository; '' is all of it
ref: HEAD                     # default
since: '2025-01-01'           # default: no limit
max_commits: 10000            # default
max_files_per_commit: 200     # default
issue_keys:
  - pattern: '\b(?:ABC|OPS)-\d+\b'
    flags: IGNORECASE
  - pattern: '\bAB#\d+\b'
requirement_id:
  pattern: '\bBR[-\s]?(\d+)\b'
  flags: IGNORECASE
  format: 'BR{:02d}'
branch_names: true            # default
"""

# Valid for the Azure DevOps source too.
PLAIN = {
    "name": "Plain",
    "code_roots": [{"name": "main", "prefixes": ["src"]}],
    "requirement_id": {"pattern": r"BR(\d+)"},
}


def test_the_adrs_sample_is_valid(tmp_path: Path) -> None:
    path = tmp_path / "git.yml"
    path.write_text(SAMPLE, encoding="utf-8")

    config = load_git_config(str(path))

    Draft202012Validator.check_schema(GIT_CONFIG_SCHEMA)
    assert config.code_roots[0].prefixes == ("",)
    assert (config.max_commits, config.max_files_per_commit, config.ref) == (10_000, 200, "HEAD")


def test_an_unquoted_date_is_read(tmp_path: Path) -> None:
    (tmp_path / "git.yml").write_text(SAMPLE.replace("'2025-01-01'", "2025-01-01"), encoding="utf-8")

    assert str(load_git_config(str(tmp_path / "git.yml")).since) == "2025-01-01"
    assert [(c.id, c.source_type) for c in ConfigsStore(str(tmp_path)).list_configs()] == [("git", "git")]


@pytest.mark.parametrize(
    "change",
    [
        {"code_roots": []},
        {"since": "last week"},
        {"since": "2025-02-30"},
        {"max_commits": 0},
        {"max_files_per_commit": 0},
        {"issue_keys": [{"pattern": "("}]},
        {"requirement_id": {"pattern": "["}},
        {"unknown": True},
    ],
)
def test_a_bad_config_is_rejected(change: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        git_config_from_dict({**PLAIN, **change})


def test_a_git_config_is_saved_so_that_it_still_reads_as_one(tmp_path: Path) -> None:
    assert detect_source_type(PLAIN) == "azure_devops"  # what makes this needed
    store = ConfigsStore(str(tmp_path))

    created = store.create_config("plain", "git", PLAIN)
    updated = store.update_config("plain", {**PLAIN, "name": "Renamed"})

    assert created.source_type == updated.source_type == "git"
    assert store.get_config("plain").source_type == "git"
    assert git_config_from_dict(store.get_config("plain").data).branch_names is True
    # An Azure DevOps config is written as before.
    azure = store.create_config("azure", "azure_devops", PLAIN)
    assert azure.data == PLAIN and store.get_config("azure").source_type == "azure_devops"


def test_the_default_rules_and_their_count() -> None:
    assert detect_source_type(CONFIG_TEMPLATES["git"]) == "git"
    assert rule_count("git", CONFIG_TEMPLATES["git"]) == 4
    assert auto_instance_name("git", "/work/billing/") == "Git repository — billing"


@contextmanager
def _client(configs_dir: Path) -> Iterator[TestClient]:
    app = create_app(db_path=":memory:", configs_dir=str(configs_dir), plugin_dirs=[], env={})
    with TestClient(app) as client:
        yield client


def test_preview_through_the_api_names_commits_and_shows_the_newest(tmp_path: Path) -> None:
    repo, shas = billing_repository(tmp_path / "repo")
    data = {**PLAIN, "max_files_per_commit": 2}
    with _client(tmp_path / "configs") as client:
        created = client.post("/api/configs", json={"id": "git", "source_type": "git", "data": data})
        assert created.status_code == 201, created.text

        response = client.post("/api/configs/git/preview", data={"source_path": str(repo.folder)})
        assert response.status_code == 200, response.text
        folder = response.json()["folder"]
        assert len(folder["documents"]) == 8
        assert folder["document"] == folder["documents"][0]
        assert folder["document"].startswith(shas["non_ascii"][:12])
        assert folder["entity_counts"]["COMMIT"] == 8
        assert [d["document"][:12] for d in folder["documents_to_check"]] == [shas["module"][:12]]

        chosen = client.post(
            "/api/configs/git/preview",
            data={"source_path": str(repo.folder), "document": folder["documents"][-1]},
        )
        assert chosen.json()["folder"]["document"].startswith(shas["module"][:12])

        unsaved = client.post(
            "/api/configs/preview",
            data={"source_type": "git", "data": json.dumps(PLAIN), "source_path": str(repo.folder)},
        )
        assert unsaved.status_code == 200, unsaved.text

        missing = client.post("/api/configs/git/preview", data={"source_path": str(tmp_path / "gone")})
        assert missing.status_code == 422
        assert missing.json()["detail"]["error_code"] == "source_not_found"

        samples = client.get("/api/configs/git/samples").json()
        assert samples == {"source_type": "git", "fixtures": [], "accepts_upload": False}


def test_a_git_sources_folder_can_be_changed_and_is_one_source_under_any_spelling(tmp_path: Path) -> None:
    with _client(tmp_path / "configs") as client:
        body = {"source_type": "git", "source_path": str(tmp_path / "repo"), "sinks": ["neo4j"]}
        created = client.post("/api/instances", json=body)
        assert created.status_code == 201, created.text
        again = client.post("/api/instances", json={**body, "source_path": f"{tmp_path}/repo/"})
        assert again.status_code == 409
        moved = client.patch(
            f"/api/instances/{created.json()['instance_id']}", json={"source_path": str(tmp_path / "moved")}
        )
        assert moved.status_code == 200, moved.text


def test_the_cli_reads_a_repository(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    repo, _ = billing_repository(tmp_path / "repo")
    (tmp_path / "git.yml").write_text(SAMPLE.replace("max_commits: 10000", "max_commits: 2"), encoding="utf-8")
    args = cli.parse_args(
        ["ingest", "--source", "git", "--path", str(repo.folder), "--sink", "dryrun",
         "--config", str(tmp_path / "git.yml")]
    )

    assert cli.run_ingest(args) == 0

    out = capsys.readouterr().out
    # `since` is 2025 and the commits are from 2023.
    assert "Done: 0 updated" in out


def test_the_cli_says_what_it_left_out(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    repo, _ = billing_repository(tmp_path / "repo")
    (tmp_path / "git.yml").write_text(
        "name: x\ncode_roots: [{name: main}]\nmax_commits: 2\n", encoding="utf-8"
    )
    args = cli.parse_args(
        ["ingest", "--source", "git", "--path", str(repo.folder), "--sink", "dryrun",
         "--config", str(tmp_path / "git.yml")]
    )

    assert cli.run_ingest(args) == 0

    out = capsys.readouterr().out
    assert "Done: 2 updated" in out and "WARNING Only the newest 2 commits" in out


@pytest.mark.neo4j
@pytest.mark.usefixtures("live_neo4j")
def test_with_neo4j_a_rerun_writes_nothing_and_a_tfvc_file_is_the_same_node(tmp_path: Path) -> None:
    repo, shas = billing_repository(tmp_path / "repo")
    (tmp_path / "git.yml").write_text(SAMPLE.replace("since: '2025-01-01'", ""), encoding="utf-8")
    fixtures = Path(__file__).resolve().parent / "fixtures"

    def ingest(source: str, path: str, config: Path) -> None:
        args = cli.parse_args(
            ["ingest", "--source", source, "--path", path, "--sink", "neo4j",
             "--config", str(config), "--db", str(tmp_path / "db.sqlite3")]
        )
        assert cli.run_ingest(args) == 0

    def graph() -> list[dict[str, Any]]:
        with get_driver().session() as session:
            return [
                dict(row)
                for row in session.run(
                    "MATCH (c:COMMIT)-[r:CHANGES]->(f:SOURCE_FILE {path: 'src/Billing/Invoice.cs'}) "
                    "RETURN c.vcs AS vcs, f.id AS file, r.updated_at AS written ORDER BY vcs, c.name"
                )
            ]

    ingest("git", str(repo.folder), tmp_path / "git.yml")
    ingest("azure_devops", f"fixture:{fixtures / 'azure_devops'}", fixtures / "azure_devops_config.yml")

    found = graph()
    assert {row["vcs"] for row in found} == {"git", "tfvc"}
    assert len({row["file"] for row in found}) == 1
    ingest("git", str(repo.folder), tmp_path / "git.yml")
    assert graph() == found
