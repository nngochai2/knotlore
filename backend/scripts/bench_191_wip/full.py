import tempfile
from pathlib import Path
import benchmark_graph_writes as b, shared
from app.db.neo4j_client import get_driver
from app.pipeline.sinks.neo4j import Neo4jSink
for name, sink, label, setup in (("today", Neo4jSink(), "", lambda s: None), ("shared label", shared.sink(None), shared.LABEL, shared.setup)):
    with get_driver().session() as s:
        b.seed(s, 0, label); setup(s); s.run("CALL db.awaitIndexes(600)").consume()
    with tempfile.TemporaryDirectory() as tmp:
        ms = b.timed(sink, range(2000), Path(tmp) / "f.db")
        again = b.timed(sink, range(2000), Path(tmp) / "f.db")
    print(f"full 2000-commit run, {name}: first {ms*2:.0f}s, read again {again*2:.0f}s", flush=True)
