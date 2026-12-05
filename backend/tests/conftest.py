import os
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]

if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

# `create_app` would otherwise discover the repo's real plugin manifests and
# autostart the enabled ones (ADR-0039). Plugin tests pass their own dirs.
os.environ["KNOTLORE_PLUGIN_DIRS"] = ""

from app.db import neo4j_client  # noqa: E402
from app.llm import ollama_client  # noqa: E402


@pytest.fixture
def live_neo4j() -> Iterator[None]:
    """A real, empty Neo4j for tests marked `neo4j` (ADR-0038).

    Points the one door (`app.db.neo4j_client`) at `NEO4J_TEST_URI`, which
    must be a throwaway database: every test starts by deleting everything
    in it. Without that variable the test is skipped locally, and fails in
    CI (`CI` set), so the CI gate can't silently go green on skips."""
    uri = os.environ.get("NEO4J_TEST_URI")
    if not uri:
        if os.environ.get("CI"):
            pytest.fail("NEO4J_TEST_URI is not set; CI must run the live Neo4j tests")
        pytest.skip("NEO4J_TEST_URI is not set (start a throwaway Neo4j to run this)")

    saved = {k: os.environ.get(k) for k in ("NEO4J_URI", "NEO4J_USER", "NEO4J_PASSWORD")}
    os.environ["NEO4J_URI"] = uri
    os.environ["NEO4J_USER"] = os.environ.get("NEO4J_TEST_USER", "neo4j")
    os.environ["NEO4J_PASSWORD"] = os.environ.get("NEO4J_TEST_PASSWORD", "password")
    neo4j_client.close_driver()
    try:
        with neo4j_client.get_driver().session() as session:
            session.run("MATCH (n) DETACH DELETE n").consume()
        yield
    finally:
        neo4j_client.close_driver()
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def mock_ollama_generate(monkeypatch, response_text: str) -> list[str]:
    """Stub `ollama_client.generate` to return `response_text`, recording
    every prompt it was called with. Shared by the prose-extraction tests
    (`test_prose_llm.py`, `test_docx_prose_extraction.py`) so the mocking
    shape doesn't drift between the unit and integration levels."""
    calls: list[str] = []

    def fake_generate(prompt: str, *, client=None) -> str:
        calls.append(prompt)
        return response_text

    monkeypatch.setattr(ollama_client, "generate", fake_generate)
    return calls
