# 0008 — A document removed from the source triggers the same cleanup as a changed document

## Status
Accepted

## Context
Spec §6.1's incremental logic only covers documents that changed content_hash: `delete_extracted_for_doc` then `write`. §4.1's `Pipeline.run` pseudocode says nothing about a document that `discover()` no longer finds at all (deleted from the vault/folder between runs). NAA itself has no answer to copy here — it never diffs against previous state; every run just MERGEs whatever it currently finds, so a removed source file's graph content simply never gets cleaned up in NAA today (a real, pre-existing gap, not something to preserve).

## Decision
`Pipeline.run` compares the newly discovered doc set against SQLite's previously-seen doc set. Any previously-seen `doc_id` missing from the current discovery is treated as deleted: run `delete_extracted_for_doc` (and explicit-edge cleanup, ADR-0009) against it, then remove its row from the SQLite hash table. Curated edges left dangling by this cleanup are orphan-flagged per §6.3, exactly as in the changed-doc case.

## Consequences
- `JobResult` needs a `removed` doc-status alongside `skipped | updated | failed`, so the Ingest results table (§9) can surface it.
- This is genuinely new behavior beyond what NAA does — not a lift, a fix.

## Amendment (2026-12-22, #94)
A document is removed only within its own Instance: the previously-seen set is the running [Instance](0025-instance-catalog-concept.md)'s hash rows, not every row for the source type.

Cleanup also runs before writing any document with no hash row for its Instance, because the graph may already hold it. Before a rewrite, cleanup keeps the nodes about to be written again and clears their old properties: deleting them would also delete other documents' edges into them, and those documents, unchanged, would not write them back. A removed document's nodes are still deleted.

## Amendment (2026-12-23, #109)
Deleting a removed document's node also deletes the links other documents had into it, and those documents, unchanged, would not write them back. The same holds for a moved document (a new id), and a link written before its target existed is never made.

So when a run records a document its Instance had no hash row for, it then re-reads the unchanged documents and writes **only their links into the new ones**, after its own writes and through the tombstone filter. Curated edges still win. Removal itself is unchanged.

- **Opt-in per adapter**, for sources whose links resolve against the other documents found. Only Obsidian does. Sources whose extraction calls a model are never re-read.
- **Retry without a schema change.** A new document's hash row is recorded at once, marked inside `content_hash` as awaiting links until the pass finishes. A cancelled or failed pass is picked up by the next run, and a cancelled run keeps the documents it wrote.
- **No repair of existing graphs.** Links lost before this change stay lost until their target is new to the Instance again. Deleting the Instance and ingesting again restores them.
- **Duplicate titles.** If a new document takes over a title, an unchanged one keeps its old link and gains one to the new document until it is next rewritten. Accepted.

## Amendment (2026-12-25, #139)
A run that discovers **no** documents where its Instance has some recorded fails before removing anything (`EmptySourceError`), like a missing folder (#122). In Docker an empty folder is often a host folder that isn't mounted, and removing every document then would empty the Instance's part of the graph.

- **Explicit override.** If the folder really is empty now, the run says so: `allow_empty_source` on `POST /jobs` (the Ingest page asks for confirmation after such a failure) or `--allow-empty-source` on `cli.py ingest --db`. Its documents are then removed as above.
- **Only all-or-nothing.** A run that finds some documents removes the missing ones as before; there is no threshold.
- An Instance with nothing recorded runs against an empty folder as usual.
- The failed job carries `error_code: empty_source` (or `source_not_found` for a missing folder), so the UI can offer the way on without parsing the message.

## Amendment (2027-01-01, #212)
An upload source is emptied only through Knotlore, so its runs may remove every document. Instead, a run fails when a recorded file is missing from its folder. See [ADR-0051](0051-documents-uploaded-from-the-browser.md).
