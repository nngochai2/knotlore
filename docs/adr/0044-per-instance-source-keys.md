# 0044 — Obsidian and docx ids include a per-Instance source key

## Status
Accepted (2026-12-23), on [#105](https://github.com/nngochai2/knotlore/issues/105).

## Context
Obsidian and docx `doc_id`s are `sha1(relative path)`, and their node ids follow from them. Two folders with the same relative path, such as two vaults that both have `Project/README.md`, share nodes: a change in one overwrites the other's, and removing the file from one deletes the node while the other still has it and, its own copy unchanged, never writes it back.

Changing the ids of an existing graph is risky. Tried on a live Neo4j: re-ingesting under new ids stranded a curated edge on the old nodes, brought back a link a person had deleted, and duplicated both notes. Renaming ids in place left the graph as it was, because a relationship hangs off the node, not its id, so only tombstones in `corrections` need remapping.

## Decision

### Ids
`doc_id = sha1(key + "\0" + relative path)`, or `sha1(relative path)` when the key is empty, both truncated as today. Node ids derive from `doc_id` as before (the note's node, `label::doc_id::req_id`, `type::doc_id::name`). The adapter is given the key when it discovers documents. Azure DevOps ids include the project URL already and have no key.

### The key
- An Instance stores its key. It is decided at the first run, after discovery and before any write, and never changes afterwards except by the split command.
- **Existing Instances that have run** (a job or a hash row) get the empty key at upgrade, so none of their ids change. Those that never ran are undecided, like new ones.
- **Instances that write to the graph, with the same source type and path, share a key.** Only the graph sink uses ids today; revisit when a second sink does.
- **A dry run stays out of these decisions.** An Instance with no graph sink stores a key for its own ids, but none is remembered for its folder, its records claim no content, its key blocks none, and `split-ids` leaves it alone.
- The **default** key is `sha1` of the canonical path: absolute and normalised, symlinks not resolved, case-folded where the file system ignores case. It is derived once and then stored, so a moved folder ([#125](https://github.com/nngochai2/knotlore/issues/125)) keeps its ids.

At the first run the first of these that applies wins:

1. **A remembered key** for `(source type, path)`. A table records the key last used for each, and deleting an Instance leaves its row, so deleting and recreating it gives the same ids. Changing an Instance's path moves its row to the new path.
2. **The default key, if the graph already holds this folder's documents under it**, as after a lost or reset database.
3. **The empty key, to adopt what an earlier version left.** This applies when the graph has nodes under this folder's unkeyed ids that no Instance's hash rows claim, and more than half of them have the content this folder has now. It covers an Instance deleted before the upgrade, a database started afresh, and `cli.py` runs without `--db`. The claim is recorded as hash rows at once, is kept through a split, and is released if the Instance's path changes before the document is written.
4. **The default key.** If another Instance or a remembered row already uses it for a different path, as when a folder moved away and another took its place, `sha1(canonical path + "\0" + n)` for the first unused `n` from 2.

### Runs without an Instance
`cli.py ingest` without `--db`, preview and the parity tests use the empty key, as today. A later Instance over the same folder adopts that content by rule 3. Running without `--db` over a folder whose Instance has a key writes a second copy; use `--db` there.

### Mounted folders
Two host folders mounted in turn at one container path are one Instance, with one key, as they are one Instance today. Mount them at different paths to keep them apart.

### No automatic migration; a split command
Existing collisions stay until someone runs `cli.py split-ids`, with the server stopped.

- It finds `doc_id`s recorded by Instances with different paths, and without `--apply` only reports them. Azure DevOps is never split.
- The user names the Instance that moves. It gets a key (rule 4). The others keep theirs.
- **Its documents that nobody shares** are renamed in place: node ids, `source_doc` on nodes and relationships, hash rows and `corrections`. Curated edges and tombstones follow. It needs each row's label (the relative path); a row without one stops the command, with advice to run the Instance once first.
- **Shared documents** keep their nodes, which stay with the Instances that don't move. The moving one gets new nodes on its next run. A tombstone touching a shared id is copied to the new id too, since `corrections` records no Instance.
- **Curated edges on a shared node** can't be attributed. They stay, and the command lists them.
- **Both sides re-ingest.** Every hash row of the moved Instance, and of each Instance that shared a document with it, is marked stale but kept, so the next run rewrites everything and removes nothing as missing. Shared nodes get their owner's content back and links point at the right copy. With prose extraction on, this calls the model again.
- **Sharing is read from hash rows**, so it refuses while any unkeyed Instance's may be incomplete: its latest job didn't complete, or left a document unrecorded, or it hasn't run since its folder was last recorded. Run it to completion from the app first, or delete it. An interrupted `cli.py` run records no job and can't be detected.
- **It refuses a graph that doesn't hold the moving folder's documents**, before planning and before finishing. The graph comes from `NEO4J_*`, apart from `--db`. Word files with no requirements have no node, so where that leaves nothing of the folder's own to find, `--own-without-nodes` says so.
- **While a split is unfinished, the Instances involved aren't ingested into the graph**, and neither is the moving folder by a recreated Instance.
- **A limit:** a deleted link on a Word requirement or prose entity that has no node at the time of the split can't be moved, since `corrections` holds no names.
- **It can be run again after a failure.** The old-to-new id map is saved in SQLite first. Graph renames match old ids, so repeating them does nothing, and the SQLite changes commit together with clearing the map.

## Consequences
- Folders ingested from now on can't share nodes. Existing collisions remain until split.
- Ids now depend on the Instance. There is still no `instance_id` on nodes and no partitioning of the graph ([ADR-0025](0025-instance-catalog-concept.md), amended).
- Two schemes exist for good: keyed and unkeyed.
- A database lost **after** a folder moved can't recover its key: the default comes from the new path, so the next run writes a second copy.
- Rule 3 is a judgement from content. A folder that mostly matches a deleted Instance's leftovers takes them over, curated edges included. That is what happens today for any matching path.
- `doc_hashes` and job labels are unchanged. The knowledge MCP's seed graph is built without an Instance, so its snapshot doesn't change.
- The implementation needs a schema change: the key on `instances`, the remembered-key table and the split command's map.

## Amendment (2026-12-28, ADR-0048; proposed with it)
A Git history Instance stores a source key too, decided and remembered by the rules above, with the commit's full SHA where a folder source has the relative path. Its document labels are for people, so `SourceDoc` names the SHA separately. `split-ids` doesn't apply to it. See [ADR-0048](0048-git-history-source-commits-keys-and-identity.md).
