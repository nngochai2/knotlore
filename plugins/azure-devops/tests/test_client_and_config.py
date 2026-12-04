import httpx
import pytest
from conftest import BASE, wi_path

from ado_mcp.config import AdoConfig, ConfigError

BASE_ENV = {"ADO_BASE_URL": "http://x/Coll/", "ADO_PROJECT": "P", "ADO_USERNAME": "u", "ADO_PASSWORD": "p"}


def test_config_reports_missing_vars():
    with pytest.raises(ConfigError, match="ADO_PROJECT, ADO_USERNAME, ADO_PASSWORD"):
        AdoConfig.from_env({"ADO_BASE_URL": "http://x"})


def test_config_defaults_and_blank_values():
    cfg = AdoConfig.from_env({**BASE_ENV, "ADO_API_VERSION": "", "KNOTLORE_MCP_PORT": ""})
    assert cfg.base_url == "http://x/Coll"
    assert cfg.api_version == "5.0"  # blank falls back to the default
    assert cfg.port == 8766  # matches plugin.yml
    assert cfg.host == "127.0.0.1"  # localhost unless KNOTLORE_BIND opts in (ADR-0032)


def test_config_reads_knotlore_bind_and_port():
    cfg = AdoConfig.from_env({**BASE_ENV, "KNOTLORE_BIND": "0.0.0.0", "KNOTLORE_MCP_PORT": "9001"})
    assert (cfg.host, cfg.port) == ("0.0.0.0", 9001)


@pytest.mark.parametrize("port", ["abc", "0", "70000"])
def test_config_rejects_a_bad_port(port):
    with pytest.raises(ConfigError, match="KNOTLORE_MCP_PORT"):
        AdoConfig.from_env({**BASE_ENV, "KNOTLORE_MCP_PORT": port})


def test_password_is_not_in_the_repr():
    assert "hunter22" not in repr(AdoConfig.from_env({**BASE_ENV, "ADO_PASSWORD": "hunter22"}))


def test_get_adds_api_version_and_json_headers(client, ado):
    ado.add("GET", wi_path("workitems/1"), {"id": 1})
    assert client.get(client.wi_url("workitems/1"), params={"$expand": "all"}) == {"id": 1}
    req = ado.requests[-1]
    assert str(req.url).startswith(f"{BASE}/Proj/_apis/wit/workitems/1?")
    assert req.url.params["api-version"] == "5.0"
    assert req.url.params["$expand"] == "all"
    assert req.headers["accept"] == "application/json"


def test_post_sends_json_body(client, ado):
    ado.add("POST", wi_path("wiql"), {"workItems": []})
    client.post(client.wi_url("wiql"), body={"query": "q"}, params={"$top": 5})
    req = ado.requests[-1]
    assert req.content == b'{"query":"q"}'
    assert req.url.params["$top"] == "5"


def test_download_returns_bytes_without_json_headers(client, ado):
    ado.add("GET", "/DefaultCollection/_apis/wit/attachments/abc", content=b"\x89PNG")
    assert client.download(f"{BASE}/_apis/wit/attachments/abc") == b"\x89PNG"
    assert "content-type" not in ado.requests[-1].headers


def test_http_errors_raise(client, ado):
    ado.add("GET", wi_path("workitems/9"), status=500)
    with pytest.raises(httpx.HTTPStatusError):
        client.get(client.wi_url("workitems/9"))
