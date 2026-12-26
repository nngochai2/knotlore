"""Azure DevOps credentials are environment variable *names* (ADR-0037, #144):
the form says so, a wrong value gets an error that says so, and the API
reports whether each named variable is set, never what it holds."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from jsonschema import ValidationError

from app.pipeline.sources.azure_devops.adapter import AzureDevOpsSourceAdapter
from app.pipeline.sources.azure_devops.client import AzureDevOpsError
from app.pipeline.sources.azure_devops.config import (
    AZURE_DEVOPS_CONFIG_SCHEMA,
    azure_devops_config_from_dict,
    validate_azure_devops_config,
)
from fakes_jobs import RecordingSink
from test_api_preview import FIXTURES_DIR, _client, _poll_until_terminal

BASE: dict[str, Any] = {
    "name": "Sample project",
    "requirement_id": {"pattern": r"BR-(\d+)"},
    "code_roots": [{"name": "billing", "prefixes": ["$/P/Main/"]}],
}
PASSWORD_AUTH = {"username_env": "ADO_USERNAME", "password_env": "ADO_PASSWORD"}


def _auth_branches() -> list[dict[str, Any]]:
    return AZURE_DEVOPS_CONFIG_SCHEMA["properties"]["auth"]["oneOf"]


# ── form copy ────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("branch", "field"),
    [(0, "pat_env"), (1, "username_env"), (1, "password_env")],
)
def test_each_credential_field_says_it_takes_a_variable_name_and_where_the_value_goes(
    branch: int, field: str
) -> None:
    prop = _auth_branches()[branch]["properties"][field]

    assert "Name of the environment variable" in prop["description"]
    assert ".env" in prop["description"]
    assert "not here" in prop["description"]
    assert prop["x-pattern-message"].startswith("Enter the name of an environment variable")


def test_the_username_field_says_how_to_write_an_ntlm_username() -> None:
    description = _auth_branches()[1]["properties"]["username_env"]["description"]

    assert "DOMAIN\\user" in description
    assert "user@domain" in description


# ── the error when a value is typed where a name belongs ─────────────────


@pytest.mark.parametrize("typed", ["DOMAIN\\jane", "DOMAIN/jane", "jane@example.test", "hunter 2!", "9lives"])
def test_a_value_where_a_variable_name_belongs_gets_an_error_that_says_so(typed: str) -> None:
    for auth in (
        {"username_env": typed, "password_env": "ADO_PASSWORD"},
        {"username_env": "ADO_USERNAME", "password_env": typed},
        {"pat_env": typed},
    ):
        with pytest.raises(ValidationError) as caught:
            validate_azure_devops_config({**BASE, "auth": auth})

        message = caught.value.message
        assert "name of an environment variable" in message
        assert "letters, digits" in message
        assert "not the username, password or token itself" in message
        assert typed not in message  # the value may be a real secret
        assert list(caught.value.absolute_path)[0] == "auth"


def test_a_good_variable_name_still_validates() -> None:
    validate_azure_devops_config({**BASE, "auth": PASSWORD_AUTH})
    validate_azure_devops_config({**BASE, "auth": {"pat_env": "_ADO_PAT_2"}})


def test_the_configs_api_422_does_not_echo_the_typed_value(tmp_path: Path) -> None:
    body = {
        "id": "ado",
        "source_type": "azure_devops",
        "data": {**BASE, "auth": {"username_env": "DOMAIN\\jane", "password_env": "hunter2 is it"}},
    }
    with _client(str(tmp_path)) as client:
        resp = client.post("/api/configs", json=body)

    assert resp.status_code == 422
    assert "name of an environment variable" in resp.text
    assert "jane" not in resp.text
    assert "hunter2" not in resp.text
    assert not (tmp_path / "ado.yml").exists()


# ── is it set? ───────────────────────────────────────────────────────────

SENTINEL = "s3cr3t-sentinel-value-DO-NOT-LEAK"


def _write_config(configs_dir: Path, auth: dict[str, Any] | None, name: str = "ado") -> None:
    import yaml

    data = {**BASE, **({"auth": auth} if auth else {})}
    (configs_dir / f"{name}.yml").write_text(yaml.safe_dump(data), encoding="utf-8")


def test_set_and_unset_variables_are_reported_by_name_and_never_by_value(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ADO_USERNAME", "DOMAIN\\" + SENTINEL)
    monkeypatch.delenv("ADO_PASSWORD", raising=False)
    _write_config(tmp_path, PASSWORD_AUTH)
    with _client(str(tmp_path)) as client:
        resp = client.get("/api/configs/ado/credentials")

    assert resp.status_code == 200
    assert resp.json() == {
        "variables": [
            {"field": "username_env", "name": "ADO_USERNAME", "is_set": True},
            {"field": "password_env", "name": "ADO_PASSWORD", "is_set": False},
        ]
    }
    assert SENTINEL not in resp.text
    assert "DOMAIN" not in resp.text


def test_a_pat_is_reported_the_same_way(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MY_PAT", SENTINEL)
    _write_config(tmp_path, {"pat_env": "MY_PAT"})
    with _client(str(tmp_path)) as client:
        resp = client.get("/api/configs/ado/credentials")

    assert resp.json() == {"variables": [{"field": "pat_env", "name": "MY_PAT", "is_set": True}]}
    assert SENTINEL not in resp.text


def test_an_empty_variable_counts_as_unset_as_the_client_does(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ADO_USERNAME", "")
    monkeypatch.setenv("ADO_PASSWORD", "x")
    _write_config(tmp_path, PASSWORD_AUTH)
    with _client(str(tmp_path)) as client:
        variables = client.get("/api/configs/ado/credentials").json()["variables"]

    assert [v["is_set"] for v in variables] == [False, True]


def test_a_config_without_credentials_reports_none(tmp_path: Path) -> None:
    _write_config(tmp_path, None)
    (tmp_path / "obsidian.yml").write_text(
        (FIXTURES_DIR / "obsidian_config.yml").read_text(encoding="utf-8"), encoding="utf-8"
    )
    with _client(str(tmp_path)) as client:
        assert client.get("/api/configs/ado/credentials").json() == {"variables": []}
        assert client.get("/api/configs/obsidian/credentials").json() == {"variables": []}


def test_credentials_of_an_unknown_config_are_not_found(tmp_path: Path) -> None:
    with _client(str(tmp_path)) as client:
        assert client.get("/api/configs/nope/credentials").status_code == 404


def test_the_credentials_endpoint_is_read_only_and_takes_no_names(tmp_path: Path) -> None:
    """Only the names the saved config holds are ever looked up, so it can't
    be used to probe the server's environment."""
    _write_config(tmp_path, PASSWORD_AUTH)
    with _client(str(tmp_path)) as client:
        assert client.post("/api/configs/ado/credentials", json={}).status_code == 405
        assert client.put("/api/configs/ado/credentials", json={}).status_code == 405
        probed = client.get("/api/configs/ado/credentials", params={"name": "PATH"})

    assert [v["name"] for v in probed.json()["variables"]] == ["ADO_USERNAME", "ADO_PASSWORD"]


def test_the_openapi_schema_has_no_field_that_could_hold_a_value(tmp_path: Path) -> None:
    from app.main import create_app

    schema = create_app(db_path=":memory:", configs_dir=str(tmp_path)).openapi()
    variable = schema["components"]["schemas"]["CredentialVariableOut"]

    assert sorted(variable["properties"]) == ["field", "is_set", "name"]
    assert variable["properties"]["is_set"]["type"] == "boolean"


# ── a rejected login names the variables, not their values ───────────────


def _live(status: int, **auth: Any) -> AzureDevOpsSourceAdapter:
    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json={"workItems": []})

    config = azure_devops_config_from_dict({**BASE, "auth": auth})
    return AzureDevOpsSourceAdapter(config, transport=httpx.MockTransport(handle))


LIVE = "https://ado.example.test/DefaultCollection/Sample"


def test_a_401_names_the_username_and_password_variables(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ADO_USERNAME", "DOMAIN\\" + SENTINEL)
    monkeypatch.setenv("ADO_PASSWORD", SENTINEL)

    with pytest.raises(AzureDevOpsError) as caught:
        _live(401, **PASSWORD_AUTH, scheme="basic").discover(LIVE)

    assert "the server rejected the credentials in ADO_USERNAME / ADO_PASSWORD" in str(caught.value)
    assert "401" in str(caught.value)
    assert SENTINEL not in str(caught.value)


def test_a_401_names_the_token_variable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MY_PAT", SENTINEL)

    with pytest.raises(AzureDevOpsError) as caught:
        _live(401, pat_env="MY_PAT").discover(LIVE)

    assert "the server rejected the credentials in MY_PAT" in str(caught.value)
    assert SENTINEL not in str(caught.value)


def test_other_failures_stay_plain_http_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MY_PAT", "x")

    with pytest.raises(AzureDevOpsError) as caught:
        _live(500, pat_env="MY_PAT").discover(LIVE)

    assert "500" in str(caught.value)
    assert "rejected the credentials" not in str(caught.value)


def test_the_credentials_error_survives_json_encoding(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MY_PAT", "x")
    with pytest.raises(AzureDevOpsError) as caught:
        _live(401, pat_env="MY_PAT").discover(LIVE)

    assert json.dumps(str(caught.value))


# ── fixture samples need no credentials (#160) ───────────────────────────


@pytest.mark.parametrize("auth", [PASSWORD_AUTH, {"pat_env": "ADO_PAT"}])
def test_fixture_samples_list_and_preview_without_reading_the_credential_variables(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, auth: dict[str, str]
) -> None:
    for name in auth.values():
        monkeypatch.delenv(name, raising=False)
    read: list[str] = []
    monkeypatch.setattr(
        "app.pipeline.sources.azure_devops.client.env_is_set", lambda name: read.append(name) or False
    )
    _write_config(tmp_path, auth)

    with _client(str(tmp_path)) as client:
        samples = client.get("/api/configs/ado/samples")
        preview = client.post("/api/configs/ado/preview", data={"fixture_id": "100"})

    assert samples.status_code == 200, samples.text
    assert samples.json()["fixtures"] == ["100", "101", "102"]
    assert preview.status_code == 200, preview.text
    assert read == []


def test_a_job_against_a_live_server_fails_naming_the_unset_variable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("ADO_USERNAME", raising=False)
    monkeypatch.setenv("ADO_PASSWORD", "hunter2-secret")
    _write_config(tmp_path, PASSWORD_AUTH)

    with _client(str(tmp_path), sinks={"neo4j": RecordingSink}) as client:
        instance = client.post(
            "/api/instances",
            json={
                "source_type": "azure_devops",
                "source_path": "https://tfs.example.test/Org/Project",
                "sinks": ["neo4j"],
            },
        ).json()
        created = client.post("/api/jobs", json={"instance_id": instance["instance_id"], "config_id": "ado"})
        job = _poll_until_terminal(client, created.json()["job_id"])

    assert job["status"] == "failed"
    assert job["error"] == "environment variable ADO_USERNAME is not set"
    assert "hunter2-secret" not in json.dumps(job)
