"""The Plugins API (spec §8, ADR-0039), through `create_app` with a fake
launcher and prober: nothing is spawned or probed for real."""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import create_app, plugin_dirs_from_env
from app.plugins.manifest import REPO_ROOT
from test_plugin_supervisor import FakeLauncher, FakeProber

CORE = """\
manifest_version: 1
id: core-kg
label: Core KG
tier: core
transport: streamable-http
run: {command: ["python", "-m", "core_kg"], port: 8765, mcp_path: /mcp}
health_path: /health
credentials:
  - {key: NEO4J_PASSWORD, label: Password, secret: true, required: true}
  - {key: NEO4J_URI, label: URI, secret: false, placeholder: "bolt://localhost:7687"}
"""

EXAMPLE = """\
manifest_version: 1
id: demo
label: Demo
description: An example plugin.
tier: example
transport: streamable-http
run: {command: ["python", "-m", "demo"], port: 8800, mcp_path: /mcp}
"""


class Ctx:
    def __init__(self, client: TestClient, launcher: FakeLauncher, prober: FakeProber, data: Path) -> None:
        self.client = client
        self.launcher = launcher
        self.prober = prober
        self.data = data


def _plugins_dir(tmp_path: Path, extra: dict[str, str] | None = None) -> Path:
    root = tmp_path / "plugins"
    for name, text in {"core": CORE, "demo": EXAMPLE, **(extra or {})}.items():
        (root / name).mkdir(parents=True)
        (root / name / "plugin.yml").write_text(text, encoding="utf-8")
    return root


@contextmanager
def _ctx(tmp_path: Path, env: dict[str, str] | None = None, extra: dict[str, str] | None = None) -> Iterator[Ctx]:
    launcher, prober = FakeLauncher(), FakeProber()
    app = create_app(
        db_path=":memory:",
        configs_dir=str(tmp_path / "configs"),
        plugin_dirs=[_plugins_dir(tmp_path, extra)],
        data_dir=str(tmp_path / "data"),
        launcher=launcher,
        prober=prober,
        env={"PATH": os.environ["PATH"], **(env or {})},
    )
    with TestClient(app) as client:
        yield Ctx(client, launcher, prober, tmp_path / "data")


@pytest.fixture
def ctx(tmp_path: Path) -> Iterator[Ctx]:
    with _ctx(tmp_path) as c:
        yield c


def _by_id(body: dict) -> dict[str, dict]:
    return {p["id"]: p for p in body["plugins"]}


def test_list_shows_tier_kind_status_and_connection_details(ctx: Ctx) -> None:
    body = ctx.client.get("/api/plugins").json()

    assert body["errors"] == []
    assert body["bind"] == "127.0.0.1"
    assert [p["id"] for p in body["plugins"]] == ["core-kg", "demo"]
    core, demo = body["plugins"]
    assert core["tier"] == "core" and core["kind"] == "local"
    assert core["status"] == "stopped"
    assert core["enabled"] is True
    assert core["port"] == 8765 and core["mcp_path"] == "/mcp"
    assert core["missing_credentials"] == ["NEO4J_PASSWORD"]
    assert demo["tier"] == "example" and demo["enabled"] is False
    assert demo["description"] == "An example plugin."


def test_core_with_missing_credentials_is_not_autostarted(ctx: Ctx) -> None:
    assert ctx.launcher.calls == []


def test_enabled_core_plugin_autostarts_and_stops_with_the_app(tmp_path: Path) -> None:
    data = tmp_path / "data" / "plugins"
    data.mkdir(parents=True)
    (data / "core-kg.env").write_text("NEO4J_PASSWORD=pw\n", encoding="utf-8")

    with _ctx(tmp_path) as ctx:
        assert len(ctx.launcher.calls) == 1
        assert ctx.launcher.calls[0][2]["NEO4J_PASSWORD"] == "pw"
        process = ctx.launcher.processes[0]
        assert not process.stopped

    assert process.stopped


def test_invalid_manifests_are_listed_as_errors_and_the_rest_still_load(tmp_path: Path) -> None:
    with _ctx(tmp_path, extra={"broken": EXAMPLE.replace("id: demo", "id: broken").replace("tier: example", "tier: gold")}) as ctx:

        body = ctx.client.get("/api/plugins").json()

        assert [p["id"] for p in body["plugins"]] == ["core-kg", "demo"]
        (error,) = body["errors"]
        assert error["path"].endswith("plugin.yml") and "broken" in error["path"]
        assert "tier" in error["message"]


def test_get_one_returns_credential_fields_without_secret_values(ctx: Ctx) -> None:
    r = ctx.client.put("/api/plugins/core-kg/credentials", json={"fields": {"NEO4J_PASSWORD": "hunter22", "NEO4J_URI": "bolt://x"}})
    assert r.status_code == 200

    body = ctx.client.get("/api/plugins/core-kg").json()

    creds = {c["key"]: c for c in body["credentials"]}
    assert creds["NEO4J_PASSWORD"] == {
        "key": "NEO4J_PASSWORD", "label": "Password", "secret": True, "required": True,
        "placeholder": "", "is_set": True, "value": None,
    }
    assert creds["NEO4J_URI"]["value"] == "bolt://x"
    assert "hunter22" not in r.text and "hunter22" not in ctx.client.get("/api/plugins").text
    assert (ctx.data / "plugins" / "core-kg.env").read_text(encoding="utf-8") == "NEO4J_PASSWORD=hunter22\nNEO4J_URI=bolt://x\n"


def test_credentials_reject_undeclared_keys(ctx: Ctx) -> None:
    r = ctx.client.put("/api/plugins/demo/credentials", json={"fields": {"PATH": "x"}})

    assert r.status_code == 422
    assert "PATH" in r.json()["detail"]


def test_unknown_plugin_is_404(ctx: Ctx) -> None:
    assert ctx.client.get("/api/plugins/nope").status_code == 404
    assert ctx.client.post("/api/plugins/nope/start").status_code == 404


def test_start_and_stop_a_local_plugin(ctx: Ctx) -> None:
    r = ctx.client.post("/api/plugins/demo/start")

    assert r.status_code == 200
    assert r.json()["status"] == "starting"
    assert r.json()["enabled"] is True
    (argv, cwd, env), = ctx.launcher.calls
    assert argv[1:] == ["-m", "demo"]
    assert cwd.name == "demo"
    assert env["KNOTLORE_MCP_PORT"] == "8800"

    ctx.prober.healthy.add("http://127.0.0.1:8800/mcp")  # no health_path: TCP counts
    ctx.prober.open_ports.add(8800)
    assert _by_id(ctx.client.get("/api/plugins").json())["demo"]["status"] == "running"

    r = ctx.client.post("/api/plugins/demo/stop")
    assert r.json()["enabled"] is False
    assert ctx.launcher.processes[0].stopped


def test_start_is_409_while_a_required_credential_is_unset(ctx: Ctx) -> None:
    r = ctx.client.post("/api/plugins/core-kg/start")

    assert r.status_code == 409
    assert "NEO4J_PASSWORD" in r.json()["detail"]


def test_a_crashed_plugin_shows_its_output(ctx: Ctx) -> None:
    ctx.client.post("/api/plugins/demo/start")
    ctx.launcher.processes[0].exit_code = 1
    ctx.launcher.processes[0].lines = ["ImportError: no module named demo"]

    demo = _by_id(ctx.client.get("/api/plugins").json())["demo"]

    assert demo["status"] == "crashed"
    assert demo["exit_code"] == 1
    assert demo["log_tail"] == ["ImportError: no module named demo"]


def test_register_an_external_server_by_url(ctx: Ctx) -> None:
    r = ctx.client.post("/api/plugins", json={"id": "acme", "label": "Acme MCP", "url": "https://mcp.example.test/mcp"})

    assert r.status_code == 201
    body = r.json()
    assert body["tier"] is None and body["kind"] == "external"
    assert body["url"] == "https://mcp.example.test/mcp"
    assert body["status"] == "unreachable"
    assert body["enabled"] is None and body["port"] is None

    ctx.prober.healthy.add("https://mcp.example.test/mcp")
    assert _by_id(ctx.client.get("/api/plugins").json())["acme"]["status"] == "reachable"


def test_external_health_url_is_used_when_given(ctx: Ctx) -> None:
    ctx.client.post(
        "/api/plugins",
        json={"id": "acme", "label": "Acme", "url": "https://mcp.example.test/mcp", "health_url": "https://mcp.example.test/health"},
    )
    ctx.prober.healthy.add("https://mcp.example.test/health")

    assert ctx.client.get("/api/plugins/acme").json()["status"] == "reachable"


@pytest.mark.parametrize(
    "body",
    [
        {"id": "Bad Id", "label": "x", "url": "https://x.example.test"},
        {"id": "ok", "label": "x", "url": "ftp://x.example.test"},
        {"id": "ok", "label": "x", "url": "not a url"},
        {"id": "ok", "label": "", "url": "https://x.example.test"},
        {"id": "ok", "label": "x", "url": "https://x.example.test", "health_url": "file:///etc/passwd"},
    ],
)
def test_register_rejects_bad_input(ctx: Ctx, body: dict) -> None:
    assert ctx.client.post("/api/plugins", json=body).status_code == 422


def test_register_never_accepts_a_command(ctx: Ctx) -> None:
    r = ctx.client.post(
        "/api/plugins",
        json={"id": "evil", "label": "x", "url": "https://x.example.test", "run": {"command": ["calc"]}},
    )

    # Extra fields are ignored, never stored: the plugin is external.
    assert r.json()["kind"] == "external"
    assert ctx.client.post("/api/plugins/evil/start").status_code == 409
    assert ctx.launcher.calls == []


def test_register_with_a_taken_id_is_409(ctx: Ctx) -> None:
    assert ctx.client.post("/api/plugins", json={"id": "demo", "label": "x", "url": "https://x.example.test"}).status_code == 409
    ctx.client.post("/api/plugins", json={"id": "acme", "label": "x", "url": "https://x.example.test"})
    assert ctx.client.post("/api/plugins", json={"id": "acme", "label": "x", "url": "https://y.example.test"}).status_code == 409


def test_external_plugins_cannot_be_started_or_given_credentials(ctx: Ctx) -> None:
    ctx.client.post("/api/plugins", json={"id": "acme", "label": "x", "url": "https://x.example.test"})

    assert ctx.client.post("/api/plugins/acme/start").status_code == 409
    assert ctx.client.post("/api/plugins/acme/stop").status_code == 409
    assert ctx.client.put("/api/plugins/acme/credentials", json={"fields": {}}).status_code == 409


def test_delete_removes_external_plugins_only(ctx: Ctx) -> None:
    ctx.client.post("/api/plugins", json={"id": "acme", "label": "x", "url": "https://x.example.test"})

    assert ctx.client.delete("/api/plugins/acme").status_code == 204
    assert ctx.client.get("/api/plugins/acme").status_code == 404
    assert ctx.client.delete("/api/plugins/acme").status_code == 404
    assert ctx.client.delete("/api/plugins/demo").status_code == 409


def test_third_party_plugins_sort_after_tiered_ones(ctx: Ctx) -> None:
    ctx.client.post("/api/plugins", json={"id": "aaa", "label": "AAA", "url": "https://x.example.test"})

    assert [p["id"] for p in ctx.client.get("/api/plugins").json()["plugins"]] == ["core-kg", "demo", "aaa"]


def test_url_override_makes_a_plugin_unmanaged(tmp_path: Path) -> None:
    with _ctx(tmp_path, env={"KNOTLORE_PLUGIN_CORE_KG_URL": "http://knowledge-mcp:8765/"}) as ctx:
        ctx.prober.healthy.add("http://knowledge-mcp:8765/health")

        core = _by_id(ctx.client.get("/api/plugins").json())["core-kg"]

        assert core["kind"] == "unmanaged"
        assert core["status"] == "reachable"
        assert core["url"] == "http://knowledge-mcp:8765"
        assert core["port"] == 8765 and core["mcp_path"] == "/mcp"
        assert core["enabled"] is None
        assert ctx.client.post("/api/plugins/core-kg/start").status_code == 409
        assert ctx.launcher.calls == []


def test_bind_setting_is_passed_to_plugins_and_reported(tmp_path: Path) -> None:
    with _ctx(tmp_path, env={"KNOTLORE_BIND": "0.0.0.0"}) as ctx:

        ctx.client.post("/api/plugins/demo/start")

        assert ctx.client.get("/api/plugins").json()["bind"] == "0.0.0.0"
        assert ctx.launcher.calls[0][2]["KNOTLORE_BIND"] == "0.0.0.0"


def test_plugin_dirs_default_to_the_repo_and_can_be_emptied() -> None:
    assert plugin_dirs_from_env({}) == [REPO_ROOT / "knowledge-mcp", REPO_ROOT / "plugins"]
    assert plugin_dirs_from_env({"KNOTLORE_PLUGIN_DIRS": ""}) == []


def test_connect_headers_are_returned_for_the_connect_snippets(tmp_path: Path) -> None:
    per_user = EXAMPLE.replace("id: demo", "id: per-user").replace("8800", "8802") + (
        'connect:\n  headers:\n    Authorization: "Basic <base64(user:api_token)>"\n'
    )
    with _ctx(tmp_path, extra={"per-user": per_user}) as ctx:
        ctx.client.post("/api/plugins", json={"id": "outside", "label": "Outside", "url": "https://x.test/mcp"})
        listed = _by_id(ctx.client.get("/api/plugins").json())
        detail = ctx.client.get("/api/plugins/per-user").json()

    expected = {"Authorization": "Basic <base64(user:api_token)>"}
    assert listed["per-user"]["connect_headers"] == detail["connect_headers"] == expected
    assert listed["demo"]["connect_headers"] == listed["outside"]["connect_headers"] == {}
