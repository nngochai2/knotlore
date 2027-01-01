# Knotlore — Domain Glossary

Terms sharpened during the [[grill-with-docs]] session against `docs/knotlore-spec.md` and NAA's real source (`D:\Cloned Projects\NAA`). See `docs/adr/` for the decisions behind these definitions.

## Rule file
A YAML file, source of truth on disk, defining how to extract structured items from one document source (e.g. docx table rows). Real shape (lifted from NAA's `parsing-rules/br_requirements.yml`, see ADR-0001):

- [[layout|layouts]] — optional: how the document writes its requirements (ADR-0049).
- `id_pattern` / `id_format` — how to recognize and normalize an item's identifier.
- `title_from` — how to derive a title (e.g. `first_line`).
- `category_signals` — a list of `{id, name, pattern, flags}` regex signals; all matches are collected (not first-match-wins).
- `named_extractions` — a list of `{id, name, pattern, group, transform, filter, deduplicate, sort}` regex extractions producing `{name: [values]}`.
- `context` — flags controlling what non-item content gets collected as document-level context.

Not chunking parameters, not LLM prompts — Loom's extraction is deterministic pattern matching, not LLM-based (ADR-0001).

## Layout
One way a Word document writes requirements: how to recognise it, where the ID and text are, and how its IDs look. A [[rule file]]'s optional `layouts` is an ordered list of them, and then nothing is read that none of them reads; without it the file means one layout, table rows with the ID in the first cell and the text in the next. A layout's `kind` says what it reads: `table` (one requirement per row), `card` (one per table of label and value rows), `heading` (a heading that starts with the ID, and what is under it) or `paragraph` (a paragraph or list item that starts with the ID, and with `reads_on` the paragraphs below it). A table is read by the first `table` or `card` layout that reads at least one requirement from it, a paragraph by the first layout of its sort that finds an ID at its start: `heading` layouts for paragraphs with an outline level, `paragraph` layouts for the rest. A typed bullet (`•`, `-`, `*`) before the ID is the list item's marker and is skipped. Layouts aren't part of a requirement's id; a layout's `id` is the [[rule id]] on what it reads. See ADR-0049.

## What wasn't read
The part of a Word document a rule file with [[layout|layouts]] didn't read but looks like it should have, said in the document's warning (ADR-0049 section 6). Apart from it, a preview lists **tables to look at**: tables nothing read that have a column of what look like IDs. Those aren't warnings, since most hold change requests, part numbers or test cases.

A preview of a folder also lists each ID the warning names, with its text and place. Those a layout's pattern matches **look missed**; those that look like an ID but that no pattern matches all of are IDs in a **different ID form**.

## Correction by example
A change to a draft's [[layout|layouts]] made by picking the cell that holds the ID or the text in one table (#184, ADR-0046). It changes the whole layout, or adds one, and is accepted only after the user has seen which requirements a run would gain, lose and change.

## Rule ID
The stable, generated `id` on each `layouts`, `category_signal` and `named_extraction` entry in a rule file — distinct from its human-editable `name`. Never changes when the rule is renamed; is the join key for `corrections.originating_rule_id` (spec §6.4). See ADR-0005.

## Entity type / Relationship type
Members of the fixed, versioned enum in `kg-schema/schema.json` (spec §5). The `_Knotlore` label that every node also carries is not one of them: it only serves the indexes (ADR-0050). Rule files map their output onto an existing type in this enum rather than declaring new Neo4j labels freely (ADR-0002). Vocabulary as of `kg-schema` 1.3.0 (ADR-0003, ADR-0036):

- **Entity types:** Obsidian (seeded from NAA's real classifier): `ARCHITECTURE`, `CONVENTION`, `TASK`, `BUSINESS_TERM`, `NOTE`, `TAG`. Knowledge types added in 1.3.0 (reached through a vault config's `subfolder_type_map` or `type_signals`): `RULE` (one business rule or invariant, a domain constraint rather than a working practice, which stays `CONVENTION`; optional `basis` property: `regulatory`, `business` or `technical`), `FLOW` (one end-to-end business process, linked to the rules and architecture it involves), `DECISION` (one "why we did X" record, ADR style). Docx: `REQUIREMENT` (added in 1.1.0 by the first docx rule file; `BR` and similar are ID prefixes, not types). Traceability: `ISSUE`, `COMMIT`, `SOURCE_FILE` (the last is a [[shared entity type]]).
- **Relationship types:** lifted from NAA's wikilink-context keyword map: `DEPENDS_ON`, `EXTENDS`, `USES`, `CONNECTS_TO`, `IMPLEMENTS`, `RELATES_TO`, `FIXES`, `RESOLVES`, `CAUSED_BY`, `FOLLOWS`, `VIOLATES`, `LINKS_TO` (default), `TAGGED_WITH` (tag-section links). Traceability: `REFERENCES` (commit → issue), `CHANGES` (commit/issue → source file), each with [[link provenance]].

## Origin
Loom-native concept (not present in NAA at all — new for this project). One of `extracted` (pipeline-inferred), `explicit` (ground truth from the source itself, e.g. wikilinks), `curated` (human-edited via the graph canvas). See spec §5, §6.

## Golden-fixture parity test
The Phase 1 quality gate (ADR-0007): run NAA's current parser and Loom's ported adapter against the same fixture inputs and assert matching output. Replaces the spec's original (inapplicable) F1-benchmark language.

## Frontmatter (Obsidian)
A note's leading `---` YAML block, which is what Obsidian's Properties feature writes. The adapter always strips it from the body and reads its `status` (which beats the header's). The per-vault config's optional `frontmatter` object says which other keys to use: a mapped `type` takes precedence over the subfolder map, keyword signals and `NOTE` (its `rule_id` is `frontmatter:<type_key>`), and the configured `property_keys` land on the entity. Its `tags` become `TAGGED_WITH` edges to tag notes, and wikilinks in its property values become edges typed by the property name. Distinct from NAA's custom header (a date line, `Status: #tag`, `Tags:`), which is still read from the text after the block. See ADR-0043.

## Parent link (docx)
The generic, source-agnostic mechanism for structuring docx-sourced requirement nodes: an optional single `parent_node_id` per item. Deliberately *not* NAA's project-specific `Flow → UseCase → Document` hierarchy, which is not part of Loom's core (ADR-0006).

## Tombstone
A durable record of a human's deletion or retype of an edge (§6.4): the latest `corrections` row for that `(from, type, to)`. `Pipeline.run` leaves tombstoned edges out of a document's rewrite, so re-ingestion doesn't silently recreate an edge a human removed. Creating the edge again lifts it. Symmetric with curated-create immunity (§6.2). See ADR-0010.

## delete_non_curated_for_doc
The (renamed, broadened) sink method that cleans up a document's prior contribution to the graph before rewriting it — covers both `origin: extracted` and `origin: explicit`, skips tombstoned edges, never touches `origin: curated`. Runs before every write of a doc that isn't hash-skipped (keeping the nodes about to be written again) and when a doc disappears from the source entirely (doc removal, ADR-0008). Formerly `delete_extracted_for_doc` in the original spec draft — see ADR-0009.

## Prose extraction
The opt-in, per-rule-file extraction path that runs a local LLM (Ollama) over a docx document's free-text content — the same text already collected by `context.include_paragraphs`/`include_non_br_tables` (see [[rule-file]]) but never mined for entities before. Runs *alongside* [[rule-file]]'s regex path, not instead of it; produces `origin: extracted` items the same as regex does. Narrows ADR-0001 rather than replacing it — regex remains the deterministic, required mechanism for tabular content; prose extraction is additive and disabled by default. See ADR-0018.

## Prose-extraction block
The `context.prose_extraction` entry in a docx rule file: `enabled` (default `false`), a stable generated `id` (same pattern as a `category_signal`/`named_extraction`'s `id`, see [[rule id]]), and `target_entity_types`/`target_relationship_types` — a user-chosen subset of `kg-schema`'s enum, not the full vocabulary. Its `id` is what gets stamped as `rule_id` on every entity/relationship [[prose extraction]] produces, so §6.4 correction-rate analytics groups it the same way as regex-derived rule_ids, no special-casing. See ADR-0018.

## Prompt version
A version marker for a prose-extraction block's prompt template, tracked per document alongside `content_hash` in SQLite. Bumping it (or changing the configured Ollama model) invalidates a document's prior LLM-derived extractions and forces re-extraction through the same `delete_non_curated_for_doc` → rewrite path used for an ordinary content change — even though the document's `content_hash` itself hasn't changed. Exists because [[prose extraction]] output isn't guaranteed reproducible across model/prompt changes the way regex output is. See ADR-0020.

## Config fingerprint
What a document was last read with, apart from its own content: the source's parsed config (without the config's own name) and the adapter's parser version. Recorded per document and Instance next to `content_hash`; a run reads the document again when it differs, so edited rules reach documents already ingested. Comments, key order and a new name leave it the same. See ADR-0020.

## Instance
A named, saved recipe of **source type + source path + sink(s)** — not the rule config, which stays mutable across its history — that owns a history of job runs against it. A folder source's path can be changed when its folder moves, keeping that history (#125) and its ids: an Obsidian or docx Instance stores a **source key** that is part of them (ADR-0044). The unit shown on the Instances page. Content hashes are recorded per instance, so a run only skips or removes its own documents. Purely a catalog/bookkeeping concept layered over the one shared Neo4j (and future shared Chroma): deleting an instance removes its bookkeeping (including its content hashes) only, never the graph/vector data its runs wrote (no cascade delete — that data is untagged and just sits there, similar to how orphaned content already works). Not to be confused with spec §2's unrelated use of "instance" to mean the shared Neo4j/Ollama deployment itself ("a single shared instance"). For Azure DevOps Server, the source path is `https://<server>/<collection>/<project>` (or `fixture:<dir>` for recorded fixtures); the area-path/WIQL filter lives in the source config, not the Instance (ADR-0037). See ADR-0025, ADR-0026.

## Upload source
A Word [[instance]] whose files people upload from the browser into a folder Knotlore makes in its data folder, unlike a source reading a folder on the server. Removed and replaced files are kept 30 days. A file missing from the folder is never taken for a removal. See ADR-0051.

## Source (UI name for an Instance)
The UI calls an [[instance]] a **Source**: the Sources page, "Add source", "Delete this source?". **Instance** stays the term in code, the API, URLs (`/instances`), stored data and these documents. Where a screen means the kind of thing read (Obsidian, Word, Azure DevOps), it says **Type**, so the two aren't confused. See ADR-0047.

## Run warning
Something about a whole job run that a user should know, such as that a limit left part of the source out. A [[source]] adapter reports it on every run while it applies, even when every document is skipped, and the run still succeeds. Distinct from a warning on one document, which a job's result holds only for the run that read it; the source's page keeps it until the document is read again (#211).

## Issue
A tracker item imported **read-only** as an `ISSUE` node, with `tracker` (e.g. `azure-devops`) and `kind` (Bug, Task, PBI…). In Azure DevOps it's called a **work item**, and that's the only tracker in v0.1. It holds title, state, iteration/area, estimate, description and acceptance criteria. It also holds `requirement_ids`, the requirement IDs it cites, which MCP tools join to `REQUIREMENT.req_id` at query time: a property, not an edge (ADR-0036). Work item links (`parent_id`, `related_ids`) and attachments (`attachment_names`, `attachment_md5s`) are query-time properties for the same reason (ADR-0037). Its document's content hash is the work item's revision number, `rev:<n>`. Write actions (creating or updating items) belong to the optional Azure DevOps MCP plugin, not to ingestion. See ADR-0030, ADR-0035, ADR-0036, ADR-0037.

## Commit
One version-control change: a git commit or a **TFVC changeset**. Both are the `COMMIT` entity type, distinguished by `vcs: git | tfvc` and their native id (SHA or changeset number). It's a link target only: `REFERENCES` points a changeset at its [[issue]]s and `CHANGES` points a commit at the [[source file]]s it touched. A git commit cites its issues by [[issue key]] instead of an edge, and may also have [[branch key]]s (ADR-0048, not yet built). Code structure is never stored (ADR-0029). Each commit or changeset is its own document. See ADR-0035, ADR-0036, ADR-0048.

## Issue key
How a git commit message names a tracker item: `ABC-123`, `#123` or `AB#123`, by patterns in the source config. A property of the [[commit]], joined to an [[issue]] when queried, so it needn't be ingested. `AB#123` means Azure DevOps work item 123. A pull request number is not an issue key. A key with no ingested issue is an [[unresolved link]]. See ADR-0048.

## Branch key
An [[issue key]] or requirement ID taken from a branch name. Git records no branch on a [[commit]], so it comes from the subject of the merge that brought the commit in, and only from the branch merged, not the one merged into. It is kept apart from the keys in the commit's own message, with the merge it came from. Squash merges, rebases and fast-forwards leave none. See ADR-0048.

## Source file
A file path that traceability links point at. Its identity is **code root + normalised repo-relative path**. The source config's prefix mappings fold TFVC server paths (`$/Project/Main/src/Foo.cs`), diff paths (`a/src/Foo.cs`) and checkout paths (`src/Foo.cs`) into one node, keeping the raw paths as properties. That way "which requirements touch this file?" works from the path an agent has open. It's the first [[shared entity type]]. See ADR-0035, ADR-0036.

## Shared entity type
An entity type listed in `kg-schema`'s `shared_entity_types` (v1.2.0: `SOURCE_FILE` only). Its nodes are linked to by many documents and **owned by none**: they're written without `source_doc`/`content_hash`, so no document's [[delete_non_curated_for_doc]] can delete them, and they're garbage-collected by the cleanup that removes their last relationship. The edges into a shared node are still owned by the documents that wrote them. See ADR-0036.

## Link provenance
Where a traceability link came from, recorded as the `via` property on the edge: `changeset <n>`, `commit <short SHA>` or `attachment <file>.diff`. When a changeset and an attached diff both link an [[issue]] to files, both links are kept and MCP tools show each one's provenance. A link the knowledge MCP joins at query time (from `requirement_ids`, `parent_id`/`related_ids` or attachments) carries a `via` naming the property it came from, such as `requirement_ids of work item 101`. See ADR-0035, ADR-0036, ADR-0038.

## Unresolved link
A link a source names that the graph can't follow: a requirement ID that no ingested spec defines, an attachment that matches no ingested document, or a parent/related work item that isn't in the graph. Knowledge MCP answers list them under `unresolved`, with their `via`, rather than dropping them, because a missing link is information. See ADR-0038.

## Sample project
The synthetic project the quickstart ingests on first start: an Obsidian vault, one docx spec with requirement tables, and recorded Azure DevOps fixtures (work items, TFVC changesets, attached diffs) read through the real adapter in fixture mode. It contains no employer data. `app/sample.py` defines it once; the seed hook turns it into one [[instance]] per source, and the seed-graph test ingests the same list, so it doubles as the end-to-end fixture. See ADR-0034, ADR-0040.

## Plugin
An MCP server listed on the MCP/Plugins page. A **local** plugin is run by the backend from its [[plugin manifest]]; an **external** plugin is a third-party server registered through the API by URL only, with no [[support tier]]. A local plugin is **unmanaged** when the deployment points the backend at a URL for it (`KNOTLORE_PLUGIN_<ID>_URL`, as the quickstart does for the knowledge MCP): the backend health-checks it but doesn't start or stop it. Not an ingestion source: those go through the internal `SourceAdapter` protocol (ADR-0031). See ADR-0031, ADR-0039.

## Plugin manifest
A local [[plugin]]'s `plugin.yml`, validated against the versioned JSON Schema (`manifest_version: 1`): identity, [[support tier]], how to run it (`run.command`, `port`, `mcp_path`), an optional health path, and its credential fields. Manifests are read only from disk; the API never accepts a command to run. Formalised from NAA's `meta.yml`. See ADR-0031, ADR-0039.

## Support tier
How much Knotlore stands behind a [[plugin]]: **core** (the knowledge MCP; ships in the quickstart), **maintained** (Azure DevOps) or **example** (Jira, Git, Jenkins, Oracle; best-effort). External plugins have no tier and show as **third-party**. See ADR-0031, ADR-0035, ADR-0039.

## Preview sample
What the Rules page previews a config against: a fixture its source adapter discovers in the fixture directory (`GET /configs/{id}/samples`), or a one-off uploaded docx or Obsidian note. An Azure DevOps work item sample also covers the changesets it links, since ingestion writes their [[commit]]s from separate documents. Preview runs the real pipeline with a `DryRunSink`, against the unsaved edits when the page sends them; nothing is written. See ADR-0024, ADR-0042.

## Stub node
In a preview graph, a node drawn for a relationship endpoint the [[preview sample]] didn't produce (an Obsidian wikilink to another note, say). It has no entity data: it shows the endpoint's name, or its id when nothing in the source named it. See ADR-0042.
