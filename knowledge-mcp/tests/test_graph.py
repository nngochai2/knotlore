"""The driver module's one guarantee beyond its queries: it can't write."""

from __future__ import annotations

import pytest
from neo4j.exceptions import ClientError

from knowledge_mcp.graph import GraphReader

pytestmark = pytest.mark.neo4j


def test_a_write_through_the_reader_is_rejected_by_neo4j(graph: GraphReader) -> None:
    with pytest.raises(ClientError):
        graph._read("CREATE (:NOTE {id: 'sneaky'})")

    assert graph.node("sneaky") is None
