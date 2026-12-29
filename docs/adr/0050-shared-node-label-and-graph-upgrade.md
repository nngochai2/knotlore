# 0050 — A shared node label, indexed, and an automatic graph upgrade

## Status
Accepted (2026-12-29), on [#191](https://github.com/nngochai2/knotlore/issues/191).

## Context
Writing a document took longer the larger the graph was: about 60 ms with 1,500 nodes and 456 ms with 24,000. The sink found nodes by `id` and `source_doc` without a label, and relationships by `source_doc` without a type, and Neo4j's indexes belong to a label or a type, so every lookup scanned. Profiling found two more scans: clearing the `orphaned` flag walked every relationship on each write, and finding the shared nodes a cleanup might unlink walked every `SOURCE_FILE`.

The patterns had no label on purpose: a relationship can be written before the node it points to, whose type isn't known yet. Per-type labels in every lookup were as fast in a prototype, but each lookup by `id` had to list every label, and a node not yet written needed a placeholder label anyway.

## Decision

### The label
Every node Knotlore writes also carries `_Knotlore` (`kg-schema`'s `NODE_LABEL`). It is not an entity type: the Graph API reports only `kg-schema` types, and `split-ids` and the knowledge MCP leave it out of what they report. A reclassified node keeps it.

### Indexes
- Nodes: `_Knotlore` by `id` and by `source_doc`.
- Relationships: every type by `source_doc` and by `orphaned`. A lookup by either is a `UNION` over the types: `kg-schema`'s, plus any other the graph has a Knotlore edge of, since a rule file written by hand can name one.

They are plain indexes, not uniqueness constraints: a graph that already held two nodes with one `id` could not take a constraint.

The two scanning queries now start from the indexed side: flagged edges for `orphaned`, and the document's own nodes and edges for shared nodes. The `orphaned` index is for files that very many commits change: with 200,000 edges into one, checking them from the node took 106 ms against 1.3 ms.

### The upgrade
`app/db/graph_schema.py` labels Knotlore's unlabelled nodes in batches of 10,000, creates any missing index and waits for them. It keeps no record of having run.

- **Before every run** that writes to the graph, and before `split-ids --apply` renames. A `MERGE` on the label does not find a node without it and would make a second one, and an earlier version, `cli.py` or a restored backup can bring such nodes in. When every node is labelled the check is two counts Neo4j keeps.
- **At server start**, in the background, so reads are quick before the first run.
- **A failure ends the run** with a message, and nothing is written. An unreachable Neo4j is reported per document, as before.
- **Interrupted or repeated**, it carries on: each step skips what is done.
- **Beside `cli.py`:** both may label the same nodes. Neither writes until its own pass has finished; a pass that loses a deadlock is tried again.

### Which nodes are Knotlore's
The database may hold other data. A node is labelled if it has an `id` and either an entity-type label with a `schema_version` or `source_doc`, or no label, no property but `id`, and either a Knotlore edge (one with an `origin`) or no edge: an endpoint written before its document.

### Reads never upgrade
The Graph API and the knowledge MCP match by the label only when every node has it, and otherwise as before. So they answer correctly on a graph not yet or partly upgraded, and the MCP server stays read-only.

## Consequences
- Time per document no longer grows with the graph.
- **Neo4j 5.23 or later** is needed (`CALL () { … }`).
- The label shows in Neo4j Browser and in users' own Cypher. A query that takes `labels(n)[0]` as the type must skip it.
- In a database that also holds other data, ingestion is just as fast, but the Graph API's and MCP's reads stay unindexed.
- A node an earlier version creates *while* a run of this one is under way is labelled by the next run; if both write the same new `id` at that moment, there are two nodes. Don't run two versions at once.
- Ingestion no longer finds another application's node by `id`.
- Going back to an earlier version works: it matches labelled nodes by `id` and keeps the label, and the next upgrade labels what it created.
