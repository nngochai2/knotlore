# 0049 — One Word source with several document layouts

## Status
Proposed, on [#181](https://github.com/nngochai2/knotlore/issues/181). No code until the maintainer accepts it. Implemented by #182.

## For the maintainer to decide

| # | Question | Recommendation |
|---|---|---|
| 1 | Which layouts beyond "one requirement per table row"? The test set can't say which are common: its author chose the mix (#194). | Cards (a table per requirement), headings, and paragraphs or list items that start with an ID. Not numbers Word generates, not IDs inside a sentence. If you know real specs that differ, that outweighs this. |
| 2 | Is the test set's definition of a requirement's text right? #182 is measured against it. | Yes for supported layouts, with two boundaries made exact and one gap accepted: see [What counts as a requirement's text](#what-counts-as-a-requirements-text). |
| 3 | An ID cell merged down several rows (#189): fix it here? | Yes: join the rows' texts. It changes the text, not the id, of documents that lose text today. |
| 4 | The same ID twice in one document: which is kept? | The one from the earliest layout in the list; within one layout the last, which is what the graph holds today. Always with a warning. |
| 5 | Should a run also warn about ID-shaped tables that no configured pattern matches? | No. Show them in the preview only. On the tuning files all six were not requirements. |
| 6 | Is it enough that unread tables are reported by the run that reads the document, and always in the preview? Later runs skip unchanged files and don't repeat it. | Yes. Repeating it needs warnings stored per document; open a separate issue if you want that. |
| 7 | Upgrading reads every Word document again, once, including the model pass where prose extraction is on. Acceptable? | Yes, and ship all of this in one release so it happens once. |

## Context
A Word rule file describes one layout: an ID in a table's first column and the text in the next cell. A folder of specs from several teams has several. On the tuning files of the #180 test set, the Word adapter with one broad `id_pattern` reads 36 of 88 requirements, and 13 of its 49 results are not requirements (change requests, part numbers, traceability rows).

A requirement's node id is `sha1(node_label::doc_id::req_id)` (ADR-0044). Nothing about where it was found is in it.

ADR-0001 (deterministic rules) and ADR-0002 (schema types only) stand.

## Decision

The word **layout** means one way a document writes requirements: how to recognise it, where the ID and text are, and how its IDs look. It goes into `CONTEXT.md` with the implementation.

### 1. Shape: an optional `layouts` list
One rule file gains `layouts`, an ordered list.

- **Without it**, the file means exactly what it means today: one layout, table rows, ID in the first cell, text in the next. Existing rule files need no change.
- **With it**, the list is the whole story: nothing is read that no entry reads. Adding the first layout in the Rules form therefore writes today's reading into the list as the first entry, so it isn't silently switched off.
- `node_label`, `title_from`, `category_signals`, `named_extractions` and `context` stay at the top and apply to every layout. A per-layout `node_label` is left out: it is part of the node id, so moving a requirement between layouts would change its id.
- `id_pattern`, `id_format` and `id_flags` at the top are inherited by each layout. A layout that sets its own `id_pattern` inherits none of the three, so another pattern's `id_format` is never applied to it.
- Each entry has a stable `id` (ADR-0005) and a `name`.

| `kind` | Reads | Own settings |
|---|---|---|
| `table` | One requirement per row | `id_header` or `id_column`; `text_header` or `text_column` |
| `card` | One requirement per table of label and value rows | `id_label`, `text_label` |
| `heading` | A heading that starts with the ID, and what is under it | — |
| `paragraph` | A paragraph or list item that starts with the ID | — |

Several prefixes need one new thing. A pattern may name its parts `prefix` and `number`, and `id_format` may use them: with `^(?P<prefix>FR|BR)[-_ ]?(?P<number>\d+)$` and `{prefix}-{number:02d}`, `BR_02` is written `BR-02`. Such a format fails today (`KeyError`), so no working config changes meaning. Changing how an existing requirement's ID is written changes its id, as it does today.

A Word `id_format` and an Azure DevOps requirement ID pattern must still write the same ID the same way for the two to join (ADR-0036).

### 2. Choosing: per table or paragraph, first match in order
- A **table** is read by the first `table` or `card` layout that reads at least one requirement from it. All its rows are read with that layout.
- A **paragraph** is read by the first matching layout of its sort: `heading` layouts for headings, `paragraph` layouts for the rest.

A heading is a paragraph with an outline level, from itself or its style, so custom heading styles count. Table-of-contents styles are skipped.

Per document can't express a file with two layouts. Per folder path ties the rules to how a drive is arranged today, and isn't needed: the sample below covers its folders without naming one.

**Where the ID ends** outside a table. The same `id_pattern` is used, usually written for a whole cell (`…$`). It is matched against the start of the paragraph up to each space or punctuation mark, and the longest full match is the ID. The punctuation after it is dropped, and the rest is the text.

### 3. Columns: by header or by position
- **By header** (`id_header`, `text_header`): matched ignoring case and extra spaces. The header row is the first row that has all the named headers; rows above it are ignored. A table without them is not this layout's. This is what tells a definition table from a traceability table with the same IDs.
- **By position** (`id_column`, `text_column`, counted from 1 as cells are read today): `id_column` defaults to 1, for tables with no header row.
- With no text column named, the text is the next cell after the ID.

A header names a grid column, so rows merged across columns don't shift it. Giving both a header and a number for one column is an error.

### 4. Beyond tables: cards, headings, and paragraphs that start with an ID
The test set can't show what is common (#194), so the grounds are what rules can do reliably:

- **Included:** structures whose ID is written in the file and whose start and end are unambiguous. A card ends with its table, a paragraph with itself, a heading section at the next heading of the same or a higher level.
- **Not numbers Word generates.** The number isn't in the paragraph's text, so Knotlore would have to reimplement Word's numbering. Worse, inserting one paragraph renumbers the rest: each shifted requirement gets another's id, and curated edges then point at the wrong one.
- **Not IDs inside a sentence.** Nothing structural separates "The desk shall record each arrival time (CS-1)." from "The payment rules below build on CS-1."
- **Not free prose.** That stays the opt-in path of ADR-0018.

Typed numbers (`3.2.1 The system shall…`) can be read by a `paragraph` layout with a numeric pattern. They renumber too, when a person retypes them, and the pattern also matches version numbers.

A `paragraph` layout reads any paragraph that starts with a matching ID, including "BR-3 is replaced by the rule in the annex." Use a narrow pattern, and check the preview.

### 5. Identity: ids don't involve layouts
The id formula is unchanged. A file without `layouts` gives the same ids, and moving its rules into a one-entry list does too (see [What was tried](#what-was-tried)).

`rule_id` is a property, not part of the id: it stays `id-pattern-match` without a list, and is the layout's `id` with one. A heading, card or paragraph requirement is a new node. Its paragraphs are no longer collected as document context, so the model pass doesn't extract them a second time.

### 6. What wasn't read
This extends the #179 warning. It is a **document warning** (`ExtractionResult.document_warning`), shown with its document in the job result and the preview. It warns about:

1. IDs matching any layout's pattern in a table no layout claimed, naming the column;
2. headings and paragraphs starting with such an ID that no layout read;
3. rows of a claimed table whose ID cell looks like an ID (letters, then a number) but matches no pattern, such as `NFR-01` where only `BR` is configured.

In 1 and 2, an ID that was read elsewhere in the same document is not reported, so traceability and test tables stay quiet. This also quietens some #179 warnings existing configs get today.

These only find prefixes some layout knows. A new team's prefix is found by looking for ID-shaped columns in unclaimed tables, which also flags part numbers, action items, change requests and test cases. So that list is in the preview only, worded as tables to look at, not as a warning (decision 5 above).

**When it shows.** A run that reads a document reports it; a later run that skips the unchanged document does not. The preview always reads, so it always shows them. Editing the rules re-reads every document, so each change to the layouts gets a fresh report.

It is not a run-level warning (`run_warnings`, #196, not merged when this was written). The pipeline asks for those right after `discover`, before any document is loaded, so showing unread tables on every run would mean opening every Word file in `discover` each time. The alternative is to store each document's warning and repeat it when the document is skipped; that is a further change, which this ADR doesn't ask for.

### 7. The same ID twice in one document
They are one node. The requirement from the earliest layout in the list is kept; among several from one layout, the last in reading order, as the graph holds today. The run warns, naming the ID. So a header-specific layout placed first beats a broad one that also claims a traceability table, wherever that table is.

No suffix is added to tell them apart: it would make ids depend on order.

**One exception (#189):** rows sharing one vertically merged ID cell are one requirement, their texts joined with line breaks. This applies with or without `layouts`.

The same ID in two documents stays two nodes, as today.

#190 (the suggester drafts a pattern that misses `REQ_1`) is **not** settled here. It is in the suggester, which drafts no layouts until #183.

## What counts as a requirement's text
The rules in `tests/fixtures/word_specs/README.md`, one by one:

| Rule | Verdict |
|---|---|
| ID as written; a Word-numbered paragraph's is the number Word shows | Confirm as what the scorer compares. Word's numbers aren't supported, so those 7 requirements stay missed. |
| Table: the text cell only; merged-ID rows joined with a line break | Confirm. |
| Card: the statement's cell | Confirm. |
| Heading: the rest of the heading, then each paragraph below | Confirm, made exact: up to the next heading of the same or a higher level, or the next requirement. Subheadings in between are included. Tables and images are **not**, so a limit given only in a table is lost from the text. |
| Numbered paragraph and list item: what follows the number or ID | Confirm, meaning that paragraph only. **Gap:** sub-bullets and continuation paragraphs are left out. Reading them needs an end rule that lists don't give reliably. |
| Inline ID: the whole paragraph | Not implemented, so #182 isn't measured on it. |
| A row with an ID and no text is a requirement | Confirm (#179). |
| A mention is not a requirement | Confirm as the aim. Rules tell them apart only by structure: headers, styles, position. |

With `title_from: first_line`, a heading requirement's title is the rest of its heading.

## Sample: the mixed folder
For `tuning/mixed_folder/`. The pattern lists the teams' prefixes on purpose: a broad one also reads the change requests (`CR-101`) in the release log.

```yaml
name: Shared drive specs
node_label: REQUIREMENT
id_pattern: '^(?:ANF|AR|BR|FB|REQ|WH)-?\d+$'
layouts:
  - {id: ly-ferry1, name: Ferry tables, kind: table, id_header: Ref, text_header: Statement}
  - {id: ly-bakery, name: Bakery tables, kind: table, id_header: Kennung, text_header: Anforderung}
  - {id: ly-clinic, name: Clinic cards, kind: card, id_label: ID, text_label: Description}
  - {id: ly-idtabl, name: ID tables, kind: table, id_header: ID}
  - {id: ly-headng, name: Headings, kind: heading}
  - {id: ly-listit, name: Lists, kind: paragraph}
```

The ferry's traceability table (`Ref | Test case`) has no `Statement` header, so no layout claims it, and its IDs were read from the table above it.

## The schema and the Rules form

### JSON Schema
One property is added to `RULE_FILE_SCHEMA`; `required` and every existing property stay.

```jsonc
"layouts": {
  "title": "Layouts",
  "description": "Ways your documents write requirements, tried in this order.",
  "type": "array",
  "minItems": 1,
  "items": {
    "oneOf": [ /* one object per kind, additionalProperties: false */ ]
  }
}
// Every branch: required ["id", "name", "kind"], kind a const, and optional
//   id_pattern (x-kind: pattern), id_format, id_flags.
// table:     id_header, text_header (strings); id_column, text_column (integers >= 1)
// card:      id_label, text_label (strings, both required)
// heading, paragraph: nothing more
```

Layout ids join the existing uniqueness check across rule lists. A header and a column number for the same column are rejected by `validate_rule_file`.

### Form and summary
- "Layouts" is a rule list like Categories, with **Add**, edit, delete and **Move up / Move down**, since order matters. A layout's kind is chosen by plain name: "A table with one requirement per row", "A small table for each requirement", "A heading that starts with the ID", "A paragraph or list item that starts with the ID". Ids are generated with an `ly-` prefix.
- The summary's sentences are static today, and "read each table row whose ID looks like …" would be wrong with a list. The schema gives a second set, used when `layouts` is present:

  > These rules are called **Shared drive specs**. Knotlore will read your documents with these layouts, trying them in order. Unless a layout says otherwise, IDs look like **…**. Each requirement becomes a **Requirement**. Its title comes from **the first line of the requirement's text**.

  Each layout is one line under it, such as "Ferry tables: table rows, ID under *Ref*, text under *Statement*".
- The descriptions of `id_pattern` and `node_label` stop saying "table row". A config card's rule count includes layouts.
- The preview gains, additively, each document's warnings and the list of ID-shaped unclaimed tables; `openapi.json` and the client are regenerated.

## Upgrading
**No migration.** No rule file, id, graph or database schema changes.

**One re-read.** The next run of each Instance reads every Word document again, once:

- the config fingerprint covers the parsed config, which gains a field (ADR-0020, #172 amendment), even for files that don't use it;
- the merged-row fix changes output for the same file and config, so `parser_version` becomes 3.

Both in one release cost one re-read. It rewrites each document's nodes and edges; curated edges stay, since ids don't change. With prose extraction on, the model runs again on every document, and as its output varies, a prose entity it no longer finds can leave a curated edge orphaned (spec §6.3).

Existing configs get identical requirements, except that a merged-ID requirement regains its lost text.

## What was tried
A throwaway prototype of these rules, run on the tuning files only; the held-aside files were not opened or scored. It is not committed. `id_format` inheritance, header matching and the end of a heading section are as implemented there; the form was not built.

| Run | Found | Wrong | Wrong text |
|---|---:|---:|---:|
| Today, one suggested draft for the whole set | 7 of 88 | 0 of 7 | 0 |
| Today, one hand-written broad pattern | 36 of 88 | 13 of 49 | 3 |
| The sample above, on `mixed_folder/` | 32 of 32 | 0 | 0 |
| One list covering every supported layout, whole set | 76 of 88 | 0 | 0 |

The 12 missed are the 5 inline IDs and the 7 Word-numbered paragraphs.

- **Ids (question 5).** `Pipeline.run` with today's adapter and one hash store gave 49 ids; a second run skipped all 22 files. The prototype adapter, reading through a one-entry list with a higher `parser_version`, updated all 22 once, gave the same 49 ids, then skipped them again. Texts matched too, and ids also matched on the sample spec and the fixture documents. The sinks were dry-run sinks; no live Neo4j.
- **Fingerprint.** Adding one empty field to the parsed config changes it.
- **Merged ID cell.** Today the adapter returns `BR1` twice with one node id, and `python-docx` gives both rows the same underlying cell, so they can be told apart from two cells with equal text.
- **A layout left out.** Removing each entry of the sample in turn, the warnings named the unread IDs every time.
- **ID-shaped tables.** With the whole-set list, six unclaimed tables have an ID-shaped column (ferry traceability, change requests, action items, part numbers, supplier codes, test cases). None is a missed requirement.
- **Noise.** With a `\d+\.\d+\.\d+` layout for typed numbers, a build number (`4.0.2`) in a test report was warned about.
- **Schema.** The sample and the existing fixture rule files validate; a card without labels, a heading with a column setting, an unknown kind and an empty list are rejected.

Not tried: real documents from any organisation, files saved by Microsoft Word (the set is generated), and requirements inside content controls, which the adapter doesn't read today.

## Consequences
- A mixed folder can be described by one source. Drafting that description stays manual until #183.
- Order in the list matters, and a broad layout placed early can take tables from a specific one.
- `rule_id` now tells which layout produced a requirement, so correction rates can be compared by layout.
- Word-numbered and inline requirements still need the documents changed, or a later decision.
- ADR-0007's parity gate is unaffected: files without `layouts` keep their output on its fixtures.
