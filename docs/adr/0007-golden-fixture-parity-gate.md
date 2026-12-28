# 0007 — Phase 1 gate uses a golden-fixture parity test, not an F1 benchmark

## Status
Accepted

## Context
The original Phase 1 gate (spec §10) required: "extraction quality on the NAA validation set is within tolerance of pre-lift scores (Entity F1 > 75%, Relationship F1 > 65%, Coverage > 60%)." Per ADR-0001, Loom lifts deterministic regex-based extraction, not probabilistic LLM extraction — there is no meaningful F1 to compute, and no such validation dataset or benchmark harness exists in NAA to begin with (§13 item 3 is moot).

## Decision
Replace the benchmark-check gate with a golden-fixture parity test: run NAA's current parser and Loom's ported adapter against the same fixture vault/docx inputs, and assert the extracted nodes/edges match (exactly, or against a recorded snapshot). This proves the port preserved NAA's behavior — the correct bar for a lift, not a rewrite.

## Consequences
- Building this fixture requires capturing NAA's actual current output for the chosen fixture vault/docx as the snapshot to diff against, before porting begins.
- Spec §13 item 3 ("Location of the extraction validation dataset") is resolved: no such dataset is needed; a golden-fixture snapshot is generated from NAA directly instead.
- If Loom later adds genuinely new extraction behavior beyond what NAA does, that behavior needs its own test — this gate only proves parity with the source being lifted.

## Amendment (2026-12-06, #62)
Loom now deliberately diverges from NAA in one place: the Obsidian adapter infers a wikilink's relationship type from the text before the link **on its own line**, and the keyword nearest the link wins (ties by `rel_keywords` order). NAA took the first `rel_keywords` entry found in its window, in dict order, so on one line like `extends X and depends on [[Y]]` the nearer keyword now wins where dict order used to. NAA searched a ±60-character window that crossed lines, so a `Related to:` line leaked onto the `Depends on:` line below it, and keywords fell out of range on long lines. We took the divergence rather than a `rel_keyword_scope` switch: the window behavior is a bug, and a switch would leave it as the default.
- **The snapshot stays NAA's output.** Regenerating it would reproduce the old behavior, since NAA is unchanged. `test_golden_fixture_parity.py` instead lists the expected divergences (`_KNOWN_EDGE_DIVERGENCES`) and fails if one stops occurring. The one on the fixture vault is Fix Login Bug → API Gateway, `RELATES_TO` in NAA and `CAUSED_BY` in Loom.
- **Headings** such as `## Depends on` over a list were left for a separate change: the #68 amendment below.

## Amendment (#68): inherited keywords
A link whose own line names no keyword may take one from the structure above it. NAA only ever typed these by its cross-line window. There is no config switch (ADR-0004).
- **Precedence:** a keyword on the link's own line, then the nearest keyword parent bullet, then the nearest keyword heading. Headings and bullets are matched like any line, ignoring the text of wikilinks in them.
- **Parent bullets** type everything indented further than themselves; a tab counts as 4 columns. Siblings and anything after the list are not typed.
- **Headings** type the list items and link-only lines beneath them, up to a heading of the same or a higher level, or the first prose paragraph. A subheading with no keyword of its own inherits. A code fence counts as prose; blank lines don't end anything.
- The fixture vault's output is unchanged by this.

## Amendment (2026-12-23, #105, [ADR-0044](0044-per-instance-source-keys.md))
Parity compares ids produced with an **empty source key**, which keeps NAA's `sha1(relative path)`. An Instance's ids differ from NAA's by design.

## Amendment (2026-12-26, #157): where the header ends
NAA counts every line after `Tags:`, up to a note's 25th, as header, so the links and keyword headings there never reach the graph. Loom now ends the tags block at the first line that is neither a tag line (`[[…]]`) nor indented, including a blank line. After a `Tags:` line, the first other line with text starts the body, so a date or `Status:` line below it is body too.
- **The suggester** (ADR-0046) takes the header's end from the same `parse_header`.
- **Existing graphs:** the hash a re-ingest compares was always of the file's text, so fixing the parser alone would leave affected notes skipped. Their hash is salted, so the next run of an Instance reads them again; other notes are still skipped. Taking over an older graph (ADR-0044) also accepts the unsalted hash, so it doesn't mistake those notes for changed ones.
- The fixture vault has no `Tags:` line, so its snapshot and the sample seed graph are unchanged.

## Amendment (2026-12-28, #179): a cell's position is its column
NAA drops a table row's empty cells and consecutive equal texts, then reads the ID from the first of what is left and the text from the second, so `BR03 | (empty) | Ann` is a requirement titled "Ann". Loom now keeps every cell, and reads a merged cell once by telling it apart by the underlying cell, not by equal text.
- **A requirement with no text** keeps its ID, is named by it, and is a warning in the job result. Unlike a prose-extraction warning (ADR-0022), it doesn't make the next run retry: the document would say the same.
- **A row whose first cell is empty** is no longer a requirement, even when the second holds an ID. IDs are read from the first column (ADR-0046), so a table with such a column of its own before them was read before and isn't now, unless it is covered next.
- **Leading columns empty in every row** of a table are left out, so a spacer column before the IDs still works. No text can shift into a requirement this way: there is none in those columns.
- **IDs that aren't read** are a warning in the job result naming the column, where a table's first column holds none and a later one does: a spacer column with a title or numbers, but also a table that only refers to requirements. A table whose IDs are read from the first column says nothing about others beside them. On the re-read below, requirements no longer read leave the graph; one holding a curated edge is kept and the edge flagged orphaned (spec §6.3).
- **The suggester** reads rows the same way, and ignores blank rows when judging whether a column holds IDs.
- **Existing graphs:** the Word adapter's `parser_version` is 2 ([ADR-0020](0020-model-prompt-version-triggers-re-extraction.md), #172 amendment), so the next run of an Instance reads every Word document again once, including the LLM pass where prose extraction is on.
- The fixture documents and the sample spec have no such row, so the golden snapshot and sample seed graph are unchanged.
