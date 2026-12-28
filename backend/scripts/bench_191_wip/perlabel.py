"""Option B: no shared label; per-label indexes, every unknown-label lookup a UNION over all labels."""
from common import *
LABEL = ""
ALL = (*LABELS, "_Stub")   # an endpoint not written yet still needs a label to be findable

def setup(session):
    for l in ALL:
        for prop in ("id", "source_doc"):
            session.run(f"CREATE INDEX kl_{l}_{prop} FOR (n:{l}) ON (n.{prop})").consume()
    for t in TYPES:
        session.run(f"CREATE INDEX kl_rel_{t} FOR ()-[r:{t}]-() ON (r.source_doc)").consume()

def ensure(key):
    seek = union("MATCH (x:{} {{id: " + key + "}}) RETURN x", ALL)
    return (f"CALL (row) {{ CALL (row) {{ {seek} }} WITH collect(x) AS found "
            "FOREACH (_ IN CASE WHEN size(found) = 0 THEN [1] ELSE [] END | "
            f"CREATE (:_Stub {{id: {key}, created_at: row.now}})) }}\n")

def bind(var, key):
    seek = union("MATCH (" + var + ":{} {{id: " + key + "}}) RETURN " + var, ALL)
    return f"CALL (row) {{ {seek} }}\n"

def rewrite(q):
    if "MERGE (n {id: row.id})" in q:
        return q.replace("MERGE (n {id: row.id})\nON CREATE SET n.created_at = row.now\n",
                         ensure("row.id") + bind("n", "row.id") + "REMOVE n:_Stub\n")
    if "MERGE (src {id: row.from_id})" in q:
        return q.replace("MERGE (src {id: row.from_id})\nMERGE (tgt {id: row.to_id})\n",
                         ensure("row.from_id") + ensure("row.to_id") + bind("src", "row.from_id") + bind("tgt", "row.to_id"))
    if "(n {source_doc: $doc_id})" in q:
        seek = union("MATCH (n:{} {{source_doc: $doc_id}}) RETURN n", ALL)
        return q.replace("MATCH (n {source_doc: $doc_id}) ", f"CALL () {{ {seek} }} WITH n ", 1)
    q = rel_by_doc(q)
    if q.startswith("MATCH (n:SOURCE_FILE)-[r]-(m)"):
        nodes = union("MATCH (:{} {{source_doc: $doc_id}})--(n) RETURN n", ALL)
        rels = union("MATCH (a)-[r:{} {{source_doc: $doc_id}}]->(b) UNWIND [a, b] AS n RETURN n", TYPES)
        return (f"CALL () {{ {nodes} UNION {rels} }} WITH n WHERE n:SOURCE_FILE "
                "RETURN collect(DISTINCT n.id) AS ids")
    if q.startswith("MATCH (a)-[cr]->(b) WHERE cr.origin"):
        out = union("MATCH (a:{})-[cr]->(b) WHERE a.id IN $ids RETURN a, cr, b", ALL)
        into = union("MATCH (a)-[cr]->(b:{}) WHERE b.id IN $ids RETURN a, cr, b", ALL)
        return (f"CALL () {{ {out} UNION {into} }} WITH a, cr, b WHERE cr.origin = 'curated' AND cr.orphaned = true "
                "AND a.unbacked IS NULL AND b.unbacked IS NULL REMOVE cr.orphaned RETURN elementId(cr) AS edge_id")
    return q

sink = make(rewrite)
