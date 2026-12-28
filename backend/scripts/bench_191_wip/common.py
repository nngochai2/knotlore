import importlib
from app.db.neo4j_client import get_driver
from app.pipeline.sinks.neo4j import Neo4jSink
ks = importlib.import_module("kg-schema")
TYPES, LABELS = ks.RELATIONSHIP_TYPES, ks.ENTITY_TYPES

class _S:
    def __init__(s, inner, rw): s.inner, s.rw = inner, rw
    def __enter__(s): s.inner.__enter__(); return s
    def __exit__(s, *e): return s.inner.__exit__(*e)
    def run(s, q, **p): return s.inner.run(s.rw(q), **p)

class _D:
    def __init__(s, inner, rw): s.inner, s.rw = inner, rw
    def session(s): return _S((s.inner or get_driver()).session(), s.rw)

def make(rw):
    return lambda driver: Neo4jSink(_D(driver, rw))

def union(template, items):
    return " UNION ".join(template.format(x) for x in items)

def rel_by_doc(q):
    head = "MATCH ()-[r {source_doc: $doc_id}]->() "
    body = union("MATCH ()-[r:{} {{source_doc: $doc_id}}]->() RETURN r", TYPES)
    return q.replace(head, "CALL () { " + body + " } WITH r ")
