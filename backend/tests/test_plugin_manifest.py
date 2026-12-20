"""Plugin manifest v1 loading and discovery (ADR-0039)."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.plugins.manifest import ManifestError, discover_manifests, load_manifest

REPO_ROOT = Path(__file__).resolve().parents[2]

VALID = """\
manifest_version: 1
id: demo
label: Demo MCP
description: A demo plugin.
tier: example
transport: streamable-http
run:
  command: ["uv", "run", "--project", ".", "python", "-m", "demo_mcp"]
  port: 8800
  mcp_path: /mcp
health_path: /health
credentials:
  - {key: DEMO_URL, label: Base URL, secret: false, required: true, placeholder: "https://demo.example.test"}
  - {key: DEMO_TOKEN, label: Token, secret: true}
"""


def _write(folder: Path, text: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "plugin.yml"
    path.write_text(text, encoding="utf-8")
    return path


def test_loads_a_valid_manifest(tmp_path: Path) -> None:
    path = _write(tmp_path / "demo", VALID)

    m = load_manifest(path)

    assert m.id == "demo"
    assert m.label == "Demo MCP"
    assert m.tier == "example"
    assert m.run.command == ("uv", "run", "--project", ".", "python", "-m", "demo_mcp")
    assert m.run.port == 8800
    assert m.run.mcp_path == "/mcp"
    assert m.health_path == "/health"
    assert m.folder == tmp_path / "demo"
    assert [(c.key, c.secret, c.required) for c in m.credentials] == [
        ("DEMO_URL", False, True),
        ("DEMO_TOKEN", True, False),
    ]
    assert m.credentials[0].placeholder == "https://demo.example.test"


def test_missing_manifest_version_is_named(tmp_path: Path) -> None:
    path = _write(tmp_path / "demo", VALID.replace("manifest_version: 1\n", ""))

    with pytest.raises(ManifestError) as exc:
        load_manifest(path)

    assert exc.value.path == path
    assert "manifest_version" in exc.value.message
    assert "missing" in exc.value.message


def test_unknown_manifest_version_is_rejected_before_the_schema(tmp_path: Path) -> None:
    path = _write(tmp_path / "demo", VALID.replace("manifest_version: 1", "manifest_version: 2"))

    with pytest.raises(ManifestError) as exc:
        load_manifest(path)

    assert "unsupported manifest_version 2" in exc.value.message
    assert "1" in exc.value.message


def test_schema_violation_names_the_field(tmp_path: Path) -> None:
    path = _write(tmp_path / "demo", VALID.replace("tier: example", "tier: gold"))

    with pytest.raises(ManifestError) as exc:
        load_manifest(path)

    assert "tier" in exc.value.message
    assert "gold" in exc.value.message


def test_third_party_is_not_a_manifest_tier(tmp_path: Path) -> None:
    path = _write(tmp_path / "demo", VALID.replace("tier: example", "tier: third-party"))

    with pytest.raises(ManifestError):
        load_manifest(path)


def test_invalid_yaml_is_a_manifest_error(tmp_path: Path) -> None:
    path = _write(tmp_path / "demo", "id: [unclosed\n")

    with pytest.raises(ManifestError) as exc:
        load_manifest(path)

    assert "YAML" in exc.value.message


def test_duplicate_credential_keys_are_rejected(tmp_path: Path) -> None:
    text = VALID.replace("key: DEMO_TOKEN", "key: DEMO_URL")
    path = _write(tmp_path / "demo", text)

    with pytest.raises(ManifestError) as exc:
        load_manifest(path)

    assert "DEMO_URL" in exc.value.message


@pytest.mark.parametrize("reserved", ["KNOTLORE_BIND", "KNOTLORE_MCP_PORT"])
def test_reserved_credential_keys_are_rejected(tmp_path: Path, reserved: str) -> None:
    path = _write(tmp_path / "demo", VALID.replace("key: DEMO_TOKEN", f"key: {reserved}"))

    with pytest.raises(ManifestError) as exc:
        load_manifest(path)

    assert reserved in exc.value.message


def test_discovery_reads_a_root_that_is_itself_a_plugin_and_subfolders(tmp_path: Path) -> None:
    _write(tmp_path / "core", VALID.replace("id: demo", "id: core").replace("8800", "8801"))
    _write(tmp_path / "plugins" / "a", VALID.replace("id: demo", "id: a").replace("8800", "8802"))
    _write(tmp_path / "plugins" / "b", VALID.replace("id: demo", "id: b").replace("8800", "8803"))
    (tmp_path / "plugins" / "not-a-plugin").mkdir()

    manifests, errors = discover_manifests([tmp_path / "core", tmp_path / "plugins"])

    assert [m.id for m in manifests] == ["core", "a", "b"]
    assert errors == []


def test_discovery_skips_invalid_manifests_and_reports_them(tmp_path: Path) -> None:
    _write(tmp_path / "plugins" / "good", VALID)
    bad = _write(tmp_path / "plugins" / "bad", VALID.replace("tier: example", "tier: gold"))

    manifests, errors = discover_manifests([tmp_path / "plugins"])

    assert [m.id for m in manifests] == ["demo"]
    assert [e.path for e in errors] == [bad]


def test_discovery_rejects_both_manifests_sharing_an_id(tmp_path: Path) -> None:
    first = _write(tmp_path / "plugins" / "a", VALID)
    second = _write(tmp_path / "plugins" / "b", VALID.replace("8800", "8801"))

    manifests, errors = discover_manifests([tmp_path / "plugins"])

    assert manifests == []
    assert sorted(e.path for e in errors) == sorted([first, second])
    for e in errors:
        assert "demo" in e.message
        assert str(first) in e.message and str(second) in e.message


def test_discovery_rejects_both_manifests_sharing_a_port(tmp_path: Path) -> None:
    _write(tmp_path / "plugins" / "a", VALID.replace("id: demo", "id: a"))
    _write(tmp_path / "plugins" / "b", VALID.replace("id: demo", "id: b"))

    manifests, errors = discover_manifests([tmp_path / "plugins"])

    assert manifests == []
    assert len(errors) == 2
    assert all("8800" in e.message for e in errors)


def test_missing_root_is_ignored(tmp_path: Path) -> None:
    assert discover_manifests([tmp_path / "nope"]) == ([], [])


def test_the_repos_own_manifests_are_valid() -> None:
    manifests, errors = discover_manifests([REPO_ROOT / "knowledge-mcp", REPO_ROOT / "plugins"])

    assert errors == []
    tiers = {m.id: m.tier for m in manifests}
    assert tiers["knowledge"] == "core"
    assert tiers["azure-devops"] == "maintained"
    assert tiers["git"] == "example"
    assert tiers["jenkins"] == "example"
    assert tiers["oracle"] == "example"
    ports = [m.run.port for m in manifests if m.run is not None]
    assert len(ports) == len(set(ports)), "two plugins claim the same port"


def _repo_manifests() -> dict[str, str]:
    """The description each manifest in the repo shows on the Plugins page."""
    paths = [REPO_ROOT / "knowledge-mcp" / "plugin.yml", *(REPO_ROOT / "plugins").glob("*/plugin.yml")]
    return {m.id: m.description for m in map(load_manifest, paths)}


def test_no_manifest_description_cites_an_adr() -> None:
    descriptions = _repo_manifests()

    assert descriptions
    assert [plugin_id for plugin_id, text in descriptions.items() if "ADR" in text] == []


@pytest.mark.parametrize(
    ("plugin_id", "warning"),
    [
        ("git", "anyone who can reach this server acts as the token's owner"),
        ("oracle", "anyone who can reach the server reads as that user"),
    ],
)
def test_the_shared_identity_warnings_stay_in_the_description(plugin_id: str, warning: str) -> None:
    # A security caveat (ADR-0032): shortening the copy must not drop it.
    assert warning in _repo_manifests()[plugin_id]


# --- connect.headers: what each user sends with their own requests (#50) -----

CONNECT = 'connect:\n  headers:\n    Authorization: "Basic <base64(user:api_token)>"\n'


def test_connect_headers_are_loaded(tmp_path: Path) -> None:
    path = _write(tmp_path / "demo", VALID + CONNECT)

    assert load_manifest(path).connect_headers == {"Authorization": "Basic <base64(user:api_token)>"}


def test_connect_headers_are_optional(tmp_path: Path) -> None:
    assert load_manifest(_write(tmp_path / "demo", VALID)).connect_headers == {}


@pytest.mark.parametrize(
    "header",
    [
        'Authorization: "Basic dXNlcjpzM2NyZXQ="',  # a real credential, not a placeholder
        'Authorization: "Bearer <token>\\r\\nX-Injected: 1"',
        '"Bad Name": "<value>"',
    ],
)
def test_a_connect_header_must_be_a_well_formed_placeholder(tmp_path: Path, header: str) -> None:
    path = _write(tmp_path / "demo", VALID + f"connect:\n  headers:\n    {header}\n")

    with pytest.raises(ManifestError) as exc:
        load_manifest(path)

    assert "connect.headers" in exc.value.message


def test_the_jenkins_plugin_declares_the_header_each_user_sends() -> None:
    manifest = load_manifest(REPO_ROOT / "plugins" / "jenkins" / "plugin.yml")

    assert manifest.connect_headers == {"Authorization": "Basic <base64(user:api_token)>"}


@pytest.mark.parametrize("plugin_id", ["git", "jenkins"])
def test_write_opt_in_is_not_described_as_a_closed_list(plugin_id: str) -> None:
    # Users decide whether to turn writes on from this text, so naming a few
    # write tools must not read as all of them.
    assert "adds write tools, including" in _repo_manifests()[plugin_id]
