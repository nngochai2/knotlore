"""Per-plugin credential files (ADR-0039)."""

from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest

from app.plugins.credentials import CredentialStore, InvalidCredentialsError
from app.plugins.manifest import CredentialField, Manifest, RunSpec


def _manifest(*fields: CredentialField) -> Manifest:
    return Manifest(
        id="demo",
        label="Demo",
        description="",
        tier="example",
        run=RunSpec(command=("x",), port=8800, mcp_path="/mcp"),
        health_path=None,
        credentials=fields,
        path=Path("plugin.yml"),
    )


URL = CredentialField(key="DEMO_URL", label="URL", secret=False, required=True)
TOKEN = CredentialField(key="DEMO_TOKEN", label="Token", secret=True, required=True)
NOTE = CredentialField(key="DEMO_NOTE", label="Note", secret=False)
M = _manifest(URL, TOKEN, NOTE)


def test_nothing_written_reads_empty(tmp_path: Path) -> None:
    store = CredentialStore(tmp_path / "plugins")

    assert store.read("demo") == {}
    assert store.missing_required(M) == ["DEMO_URL", "DEMO_TOKEN"]


def test_write_then_read_round_trips_including_equals_and_spaces(tmp_path: Path) -> None:
    store = CredentialStore(tmp_path / "plugins")

    store.write(M, {"DEMO_URL": "https://x.example.test/a?b=c", "DEMO_TOKEN": " tok=en "})

    assert store.read("demo") == {"DEMO_URL": "https://x.example.test/a?b=c", "DEMO_TOKEN": " tok=en "}
    assert store.path("demo") == tmp_path / "plugins" / "demo.env"
    assert store.missing_required(M) == []


def test_empty_or_missing_secret_keeps_its_value(tmp_path: Path) -> None:
    store = CredentialStore(tmp_path)
    store.write(M, {"DEMO_URL": "u", "DEMO_TOKEN": "secret"})

    store.write(M, {"DEMO_URL": "u2", "DEMO_TOKEN": ""})
    assert store.read("demo")["DEMO_TOKEN"] == "secret"

    store.write(M, {"DEMO_URL": "u3"})
    assert store.read("demo") == {"DEMO_URL": "u3", "DEMO_TOKEN": "secret"}


def test_empty_non_secret_clears_it_and_missing_keeps_it(tmp_path: Path) -> None:
    store = CredentialStore(tmp_path)
    store.write(M, {"DEMO_URL": "u", "DEMO_NOTE": "n"})

    store.write(M, {"DEMO_NOTE": ""})

    assert store.read("demo") == {"DEMO_URL": "u"}


def test_undeclared_keys_are_rejected_and_nothing_is_written(tmp_path: Path) -> None:
    store = CredentialStore(tmp_path)

    with pytest.raises(InvalidCredentialsError) as exc:
        store.write(M, {"DEMO_URL": "u", "PATH": "/evil"})

    assert "PATH" in str(exc.value)
    assert store.read("demo") == {}


@pytest.mark.parametrize("bad", ["a\nb", "a\rb", "a\x00b"])
def test_values_with_line_breaks_are_rejected(tmp_path: Path, bad: str) -> None:
    store = CredentialStore(tmp_path)

    with pytest.raises(InvalidCredentialsError):
        store.write(M, {"DEMO_URL": bad})


def test_view_hides_secret_values(tmp_path: Path) -> None:
    store = CredentialStore(tmp_path)
    store.write(M, {"DEMO_URL": "u", "DEMO_TOKEN": "s3cr3t-value"})

    view = {v.key: v for v in store.view(M)}

    assert view["DEMO_URL"].value == "u" and view["DEMO_URL"].is_set
    assert view["DEMO_TOKEN"].value is None and view["DEMO_TOKEN"].is_set
    assert view["DEMO_NOTE"].value is None and not view["DEMO_NOTE"].is_set
    assert "s3cr3t-value" not in repr(store.view(M))


def test_values_for_undeclared_keys_in_the_file_are_ignored(tmp_path: Path) -> None:
    store = CredentialStore(tmp_path)
    store.path("demo").parent.mkdir(parents=True, exist_ok=True)
    store.path("demo").write_text("DEMO_URL=u\nSTALE=x\n# comment\n\n", encoding="utf-8")

    assert store.env_for(M) == {"DEMO_URL": "u"}


@pytest.mark.skipif(os.name == "nt", reason="POSIX file modes")
def test_file_is_owner_only(tmp_path: Path) -> None:
    store = CredentialStore(tmp_path)
    store.write(M, {"DEMO_URL": "u"})

    assert stat.S_IMODE(store.path("demo").stat().st_mode) == 0o600
