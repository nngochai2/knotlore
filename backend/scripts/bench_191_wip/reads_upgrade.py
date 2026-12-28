import sys, time
import benchmark_graph_writes as b
from app.db.neo4j_client import get_driver
T = sys.argv[1:] and int(sys.argv[1]) or 16000
def run(s, q, **p):
    t = time.perf_counter(); s.run(q, **p).consume(); return (time.perf_counter()-t)*1000
def med(s, q, **p):
    run(s, q, **p); return sorted(run(s, q, **p) for _ in range(9))[4]
with get_driver().session() as s:
    b.seed(s, T, "")
    cid, fid = b._sha(f"commit:{T//2}"), b._files(T//2)[0][0]
    ids = [b._sha(f"commit:{i}") for i in range(200)]
    Q = {
     "node by id (graph node_exists, MCP node)": ("MATCH (n{L} {id: $id}) RETURN 1 LIMIT 1", dict(id=cid)),
     "MCP edges of a node": ("MATCH (n{L} {id: $id})-[r]->(o) RETURN type(r), labels(o)", dict(id=cid)),
     "MCP changers of a file": ("MATCH (x)-[r:CHANGES]->(f:SOURCE_FILE{L} {id: $id}) RETURN x.id", dict(id=fid)),
     "Graph page: 200 nodes by id": ("MATCH (n{L}) WHERE n.id IN $ids RETURN n.id", dict(ids=ids)),
     "Graph page: edges among 200": ("MATCH (a{L})-[r]->(b{L}) WHERE a.id IN $ids AND b.id IN $ids RETURN type(r)", dict(ids=ids)),
     "find an edge (curate/find)": ("MATCH (a{L} {id: $a})-[r:CHANGES]->(b{L} {id: $b}) RETURN 1 LIMIT 1", dict(a=cid, b=fid)),
     "Graph overview (top 500 by degree)": ("MATCH (n{L}) WHERE n.id IS NOT NULL WITH n, COUNT { (n)--() } AS d ORDER BY d DESC, n.id LIMIT 500 RETURN n.id", {}),
     "search by name": ("MATCH (n{L}) WHERE n.id IS NOT NULL WITH n, toLower(coalesce(n.name,'')) AS name WHERE name CONTAINS 'commit 77' RETURN n.id LIMIT 20", {}),
    }
    before = {k: med(s, q.replace("{L}", ""), **p) for k, (q, p) in Q.items()}
    total = s.run("MATCH (n) RETURN count(n) AS c").single()["c"]
    rels = s.run("MATCH ()-[r]->() RETURN count(r) AS c").single()["c"]
    print(f"upgrade of {total:,} nodes, {rels:,} relationships")
    t = time.perf_counter()
    s.run("MATCH (n) WHERE NOT n:_Knotlore AND n.id IS NOT NULL AND (n.schema_version IS NOT NULL OR (size(labels(n))=0 AND keys(n)=['id'])) "
          "CALL (n) { SET n:_Knotlore } IN TRANSACTIONS OF 10000 ROWS").consume()
    a = time.perf_counter()
    for p in ("id", "source_doc"): s.run(f"CREATE INDEX kl_{p} IF NOT EXISTS FOR (n:_Knotlore) ON (n.{p})").consume()
    for ty in b._kg_schema.RELATIONSHIP_TYPES: s.run(f"CREATE INDEX kl_rel_{ty} IF NOT EXISTS FOR ()-[r:{ty}]-() ON (r.source_doc)").consume()
    s.run("CALL db.awaitIndexes(600)").consume()
    c = time.perf_counter()
    print(f"label: {a-t:.1f}s, indexes built: {c-a:.1f}s")
    print("check on an upgraded graph: %.0f ms" % med(s, "MATCH (n) WHERE NOT n:_Knotlore AND n.id IS NOT NULL AND (n.schema_version IS NOT NULL OR (size(labels(n))=0 AND keys(n)=['id'])) RETURN count(n)"))
    print("| read query | today, ms | shared label, ms |\n|---|---|---|")
    for k, (q, p) in Q.items():
        print(f"| {k} | {before[k]:.1f} | {med(s, q.replace('{L}', ':_Knotlore'), **p):.1f} |")
    # a hot file: one file changed by every commit
    s.run("CREATE (:SOURCE_FILE:_Knotlore {id:'hot'})").consume()
    s.run("MATCH (c:COMMIT), (h:_Knotlore {id:'hot'}) CREATE (c)-[:CHANGES {origin:'explicit'}]->(h)").consume()
    trav = ("CALL () { MATCH (a:_Knotlore)-[cr]->(b) WHERE a.id IN $ids RETURN cr UNION MATCH (a)-[cr]->(b:_Knotlore) WHERE b.id IN $ids RETURN cr } "
            "WITH cr WHERE cr.origin='curated' AND cr.orphaned = true RETURN elementId(cr)")
    for ty in b._kg_schema.RELATIONSHIP_TYPES: s.run(f"CREATE INDEX kl_orph_{ty} IF NOT EXISTS FOR ()-[r:{ty}]-() ON (r.orphaned)").consume()
    s.run("CALL db.awaitIndexes(600)").consume()
    idx = "CALL () { " + " UNION ".join(f"MATCH (a)-[cr:{ty} {{orphaned: true}}]->(b) WHERE a.id IN $ids OR b.id IN $ids RETURN cr" for ty in b._kg_schema.RELATIONSHIP_TYPES) + " } RETURN elementId(cr)"
    print(f"orphan check for a file with {T:,} incoming edges: traversal {med(s, trav, ids=['hot']):.1f} ms, orphaned-index {med(s, idx, ids=['hot']):.1f} ms")
