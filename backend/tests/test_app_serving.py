"""One service (ADR-0033, ADR-0040): the API lives under `/api`, and when
`static_dir` is set the built frontend is served from `/`, with any other
non-API path falling back to `index.html` so client-side routes survive a
reload."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import create_app


@contextmanager
def _client(tmp_path: Path, static_dir: Path | None = None) -> Iterator[TestClient]:
    app = create_app(
        db_path=":memory:",
        configs_dir=str(tmp_path / "configs"),
        static_dir=str(static_dir) if static_dir else None,
        plugin_dirs=[],
        data_dir=str(tmp_path / "data"),
        env={},
    )
    with TestClient(app) as client:
        yield client


def _built_frontend(tmp_path: Path) -> Path:
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<!doctype html><title>Knotlore</title>", encoding="utf-8")
    (dist / "assets" / "app.js").write_text("console.log('app')", encoding="utf-8")
    return dist


def test_health_is_under_api(tmp_path: Path) -> None:
    with _client(tmp_path) as client:
        resp = client.get("/api/health")

    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_routers_are_mounted_under_api_only(tmp_path: Path) -> None:
    with _client(tmp_path) as client:
        assert client.get("/api/instances").status_code == 200
        assert client.get("/instances").status_code == 404


def test_without_static_dir_the_root_serves_nothing(tmp_path: Path) -> None:
    with _client(tmp_path) as client:
        assert client.get("/").status_code == 404


def test_static_dir_serves_index_and_assets(tmp_path: Path) -> None:
    with _client(tmp_path, _built_frontend(tmp_path)) as client:
        index = client.get("/")
        asset = client.get("/assets/app.js")

    assert index.status_code == 200
    assert "<title>Knotlore</title>" in index.text
    assert asset.status_code == 200
    assert "console.log" in asset.text


def test_client_side_routes_fall_back_to_index(tmp_path: Path) -> None:
    with _client(tmp_path, _built_frontend(tmp_path)) as client:
        resp = client.get("/instances/abc123")

    assert resp.status_code == 200
    assert "<title>Knotlore</title>" in resp.text


def test_unknown_api_paths_stay_json_404s(tmp_path: Path) -> None:
    with _client(tmp_path, _built_frontend(tmp_path)) as client:
        resp = client.get("/api/no-such-thing")

    assert resp.status_code == 404
    assert resp.headers["content-type"].startswith("application/json")


def test_static_fallback_never_escapes_the_static_dir(tmp_path: Path) -> None:
    (tmp_path / "secret.txt").write_text("do not serve", encoding="utf-8")
    with _client(tmp_path, _built_frontend(tmp_path)) as client:
        resp = client.get("/..%2Fsecret.txt")

    assert "do not serve" not in resp.text


def test_head_on_a_client_side_route_is_ok(tmp_path: Path) -> None:
    with _client(tmp_path, _built_frontend(tmp_path)) as client:
        assert client.head("/instances").status_code == 200


def test_a_static_dir_without_index_fails_at_startup(tmp_path: Path) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()

    with pytest.raises(RuntimeError, match="index.html"):
        create_app(db_path=":memory:", configs_dir=str(tmp_path / "configs"), static_dir=str(empty), plugin_dirs=[], env={})
