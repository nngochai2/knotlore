"""Option A: a shared :_Knotlore label, indexes, and the two scanning queries rewritten."""
from common import *
LABEL = "_Knotlore"
REWRITE_SCANS = True

def setup(session):
    for prop in ("id", "source_doc"):
        session.run(f"CREATE INDEX kl_{prop} FOR (n:_Knotlore) ON (n.{prop})").consume()
    for t in TYPES:
        session.run(f"CREATE INDEX kl_rel_{t} FOR ()-[r:{t}]-() ON (r.source_doc)").consume()

def rewrite(q, scans=True):
    for var, key in (("n", "row.id"), ("src", "row.from_id"), ("tgt", "row.to_id")):
        q = q.replace(f"MERGE ({var} {{id: {key}}})", f"MERGE ({var}:_Knotlore {{id: {key}}})")
    q = q.replace("(n {source_doc: $doc_id})", "(n:_Knotlore {source_doc: $doc_id})")
    q = rel_by_doc(q)
    if not scans:
        return q
    if q.startswith("MATCH (n:SOURCE_FILE)-[r]-(m)"):
        rels = union("MATCH (a)-[r:{} {{source_doc: $doc_id}}]->(b) UNWIND [a, b] AS n RETURN n", TYPES)
        return ("CALL () { MATCH (:_Knotlore {source_doc: $doc_id})--(n) RETURN n UNION " + rels +
                " } WITH n WHERE n:SOURCE_FILE RETURN collect(DISTINCT n.id) AS ids")
    if q.startswith("MATCH (a)-[cr]->(b) WHERE cr.origin"):
        return ("CALL () { MATCH (a:_Knotlore)-[cr]->(b) WHERE a.id IN $ids RETURN a, cr, b UNION "
                "MATCH (a)-[cr]->(b:_Knotlore) WHERE b.id IN $ids RETURN a, cr, b } WITH a, cr, b "
                "WHERE cr.origin = 'curated' AND cr.orphaned = true AND a.unbacked IS NULL AND b.unbacked IS NULL "
                "REMOVE cr.orphaned RETURN elementId(cr) AS edge_id")
    if "WHERE n.id IN $ids AND NOT EXISTS" in q:
        return q.replace("MATCH (n:SOURCE_FILE)", "MATCH (n:SOURCE_FILE:_Knotlore)")
    return q

sink = make(rewrite)
