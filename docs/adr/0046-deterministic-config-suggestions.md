# 0046 — Deterministic config suggestions

## Status
Accepted (2026-12-26). Implements #153. Applies ADR-0001 (rules, not a model), ADR-0002 (only schema types) and ADR-0004 (per-source YAML config) to how a config starts.

## Context
A new source started from a blank or default config, which the user then fitted to their folder by hand. Knotlore can read the folder first and propose a draft, but a guess the user can't check, or one applied without their say, would undo what the Rules editor is for. Decided in a design round on 2026-12-26 (#153).

## Decision
- **Read-only, deterministic, with evidence.** `POST /configs/suggest {source_type, source_path}` reads a sample of an Obsidian or Word folder and returns `{draft, suggestions, unmapped, sampled}` (plus the draft's `json_schema` and the `scanned`/`found` counts). The same folder always gives the same draft, byte for byte: keys and lists are sorted. Every suggestion and finding says what it is based on, e.g. "folder `Architecture/`: 23 notes → ARCHITECTURE". No LLM (ADR-0001 stands).
- **Nothing is applied without review.** Confident guesses go into the draft. Uncertain ones come back with `applied: false` and a `path`/`value`, and the UI lists them unticked; only a tick puts them in. The YAML never marks anything as unsure. The endpoint writes nothing; the draft opens unsaved in the Rules editor's side panel, previewed with `POST /configs/preview` (an unsaved new config against the folder), and is saved only through `POST /configs`. It never changes an existing config.
- **Schema types only (ADR-0002).** A folder, phrase, heading or value that matches no entity or relationship type is listed in `unmapped` as "no matching type" and never becomes a type.
- **Limits are server settings.** At most `KNOTLORE_SUGGEST_MAX_NOTES` notes (2000) or `KNOTLORE_SUGGEST_MAX_DOCX` Word files (50), for about `KNOTLORE_SUGGEST_SECONDS` (10). Files are read in sorted path order, and `sampled` says when only part of the folder was read. A missing, unreadable or empty folder gets a run's messages and Docker hints (#122, #139).
- **One pure module per source type** under `backend/app/pipeline/suggest/` (`obsidian.py`, `docx.py`), given what was read and reading nothing themselves; `suggest/__init__.py` does the reading.
- **Obsidian:** the tags folder is the folder whose notes are named on `Tags:` lines (or in frontmatter `tags`); the main folder is, of the rest, the one with the most notes with a `Status:`/`Tags:` header (or frontmatter `status`/`tags`). Those two are included; templates, attachments, archives and other folders are listed as not included. A subfolder gets a type only when its name is a type or a close synonym (`Architecture`, `ADR`/`Decisions`, `Tasks`, `Glossary`, `Conventions`, `Rules`, `Flows`). A phrase before links becomes a relationship keyword when it is a relationship-type synonym in at least 3 notes (fewer: unticked); the defaults are kept. A heading that links sit under in at least 30% of notes becomes a keyword heading for its closest type (`References` → REFERENCES; fewer: unticked). `Status:` markers stay status.
- **Word:** an ID-like first column (`BR01`, `REQ-12`) gives `id_pattern` and `id_format` for its most common prefix (one prefix per config; others are reported), a text second column gives `title_from: first_line`, and a `Category`/`Type` column's values give unticked category signals. An ID-like column that isn't first is reported, since the rule engine reads IDs from the first column. Designed on the bundled sample and common patterns; to be tuned on a real spec.
- **Not yet:** Azure DevOps (later, limited to the requirement ID pattern), frontmatter type maps, and suggestions for an existing config.

## Consequences
- Golden tests (`backend/tests/test_suggest.py`, `tests/fixtures/golden/suggest_*.json`) pin the drafts for three synthetic fixtures: a vault shaped like the maintainer's, a vault with type-named folders, frontmatter and keyword phrasing, and the bundled Word sample. A change to a rule shows up as a golden diff to review (`REGEN_SUGGEST_GOLDEN=1`).
- The suggester takes where a note's NAA header ends from the adapter's `parse_header`, so both read the same body (#157, ADR-0007 amendment).
- A sample read in path order can miss a folder that sorts late in a vault over the cap; the notice says so, and the cap can be raised.

## Amendment (2026-12-29): table layouts for Word (#183, #190)

Replaces the **Word** bullet of the decision, including "one prefix per config" and the reading of IDs from a first column. The rest of the decision stands: deterministic, with evidence, nothing applied without review.

**Columns.** A table's ID column is the one where at least 80% of the filled cells are an ID and nothing else, with the most distinct IDs. The text column is chosen by its header (`Requirement`, `Statement`; then `Description`, `Details` and the like), by content when two such names differ in length twice over, or, with no familiar name, when one column alone holds long, varied text.

**Layouts.** The draft has one `table` layout (ADR-0049) per way of naming the ID column, the text column's names gathered into it in the order that gives each sampled table its own column; prefixes never split a layout. Tables without a header are named by column number, and their layouts come last.

**Ticked or not.** A layout is ticked when its text column is under a header that says it holds requirements, or its ID prefixes are common ones or appear under such a header elsewhere; it has at least two rows; and it takes no more than a tenth of its rows from a column other than the one expected. Otherwise it is offered unticked. A table that looks like another kind (test cases, change history, actions, parts, risks, traceability) is only listed, with a sample row. A wrong text that looks right is worse than a missed one.

**IDs.** One top-level pattern lists the prefixes of the ticked layouts. Letters-separator-number IDs are written one way, as before (`BR{:02d}`, or `{prefix}{number:02d}` with several prefixes, so `BR-1` and `FR-1` stay apart), since requirement IDs join issues and commits by exact match (ADR-0036). A layout with any other shape (`FR-4.3`, `FR-APP-1`) has its own pattern and keeps IDs as written, and the draft says so. Every drafted pattern matches the IDs it was drafted from (#190). Where prefixes are written with different widths, one width, the longest, applies to all of them.

**Trying the draft.** The drafted rules are run over the sampled tables, and each layout's evidence says how many requirements it read in how many documents, and which rows it didn't.

**Sampling.** Word files are taken from each subfolder in turn.

**Known limit.** A traceability table with the same headers and prefixes as the table that defines the requirements is read as well, and its row wins; a run's duplicate-ID warning reports it.

## Amendment (2026-12-30): card, heading and paragraph layouts (#183)

**Cards.** A table that isn't one of rows, with a label followed by an ID, is a requirement card. A label is the ID's only if its ID is the first in the card, within the first two rows (three under a `Field | Value` row), and differs on every card of one document: rows such as "Dependencies" or "Requirement(s)" hold other requirements' IDs. The text label is chosen as a text column is, except that a `Business rule` row is a side note there: it is the text only when no other row can be, and never counts as a requirement header. A card is ticked as a table is, but one labelled as a use case (`Use Case ID`, `Use Case Name`, `UC ID`) has no requirement header either.

**Headings and paragraphs.** A line that starts with an ID, cut off as the rules cut it (ADR-0049). Numbered captions (`FIGURE 1`, `SECTION 2`) aren't IDs. Each prefix is judged on its own: ticked when it has two IDs or more, 90% of them appear once, and it is a common one (`RQ` excepted) or at least 80% of its texts say shall, must or should. A prefix under a traceability, change, test or risk heading, or whose IDs ticked tables and cards already read, is only listed. Typed numbers (`3.2.1`) are offered unticked, since renumbering changes them. IDs inside sentences are never drafted.

**Reading on.** A title with text below it says a paragraph layout should read on; a full sentence says it shouldn't; a title with nothing below says neither. `reads_on` follows the majority of those that say, given two or more for it, and the layout is ticked only when 80% agree.

**Patterns.** Layouts are tried in the order tables, cards, headings, paragraphs. Card, heading and paragraph layouts carry a pattern of their own prefixes unless the shared one is just that, so a mention of a table's ID in a sentence isn't read as a requirement. All ticked layouts write numbers to one width. The drafted rules are tried on whole documents, so the evidence counts what a run reads.

**Reviewed by results (#184).** A Word draft opens on a review, not on its rules: each layout's requirements and documents counted by a preview of the whole folder, a few of them as read, what looks missed, and the tables nothing read. Unticked layouts carry sample rows and say why they are unticked; those whose prefixes usually name something else (`UC`, `US`, `AC`, `MSG` and the like) or whose IDs are too few or repeated are listed last.

**Corrected by example (#184).** On the review the user picks the cell that holds the ID or the text, in the table a requirement or a missed ID came from, or in a table nothing read. Both only change the draft, after showing what a run would write differently over the whole folder, by document and ID: requirements lost, changed and gained.

- A correction changes the layout that reads the table, never one row. A header over the picked column goes first in that field's names and the others stay, so tables that used them still read. There is no "only this table": tables with the same headers change together, and the counts say so.
- A column without a header, or with a header another column has too, is found by its number, which replaces that field's names. If the layout reads other tables through those names, the case gets a layout of its own, tried just before, and the pick is refused if any other table would then be read differently.
- A card finds a value by the label left of it.
- If the layout's pattern doesn't match every ID it reads and every ID of the picked column, it gets one that does.
- A new layout is a `table` layout, tried last, with the picked table's ID prefixes only. Tables with the same headers often hold change requests or risks, so their prefixes are listed to add, not added.

Headings and paragraphs have no cells and aren't corrected this way.

**Unfamiliar prefixes apart (#184).** Among the unticked heading and paragraph layouts, prefixes that are neither familiar nor worded as requirements are never grouped with the others, so that turning on a familiar prefix read only once doesn't bring use cases along. This changes what is offered, never what is ticked. Tables that mix prefixes stay one layout.

## Amendment (2026-12-31): one unusual ID no longer changes how the others are written (#208)

Replaces, in the **IDs** paragraph of the 2026-12-29 amendment, "A layout with any other shape has its own pattern and keeps IDs as written", and everything said there and in **Patterns** about number widths.

**Why.** One ID such as `FR-15.1` or `FR-APP-1` gave its layout `id_format: "{}"`, so `FR-1` there and `FR01` elsewhere became two requirements, in places within one document.

**Two branches.** A layout with both shapes gets a pattern with one branch for letters-separator-number IDs, which has the number's group, and one for all others, which doesn't: `^(?:FR[-\s]*(\d{1,6})|(?:FR)[-\.\s]*\d+(?:[._‐‑-]\d+)*[a-z]?)$` with `FR{:02d}`. A format already leaves an ID as found when its group, or a named part, matched nothing (ADR-0049), so the rule schema and engine don't change, and saved rule files give the ids they gave. A layout with one shape is drafted as before. IDs with tails are still kept as written and listed as such; only those are listed.

A new group meaning "keep this as written", and a format with a tail part (`{prefix}{number:02d}{rest}`), were not needed; the latter would not have covered `FR-APP-1`.

**One width.** All layouts of a draft write numbers to one width, so that no ID is written two ways:

- the ticked layouts to the widest among their IDs;
- an unticked layout to the same width, so that turning it on agrees with the others. It takes its own only where no ticked layout writes a number;
- a layout added or changed on the review to the draft's width, and its own only where the draft has none. Of several widths (a hand-edited draft), the rule file's own `id_format` decides where it is used (a layout without its own pattern, or, with no layouts, a pattern that reads the IDs in hand, so that the default rules left in a draft with nothing ticked set no width), else the most common among the layouts, the widest of equals.

A narrower width loses nothing: the number is read as an integer, so `FR-0001` under `FR{:02d}` is `FR01`.

**Known limits.**

- With several prefixes the format is `{prefix}{number:02d}`, which keeps the prefix as written: `br-1` is `br01`, while a one-prefix layout writes `BR01`.
- Where nothing is ticked, two unticked layouts can have different widths, and turning both on writes a shared ID two ways.
- A prefix that had only IDs with tails in the sample has no number branch, so a simple ID of it found later is kept as written, as before.

## Amendment (2027-01-01): saved Word rules are reviewed on their source's folder (#215)

The review is no longer only for a suggested draft. A Word source's page has "Review rules", which opens it with the rules of the source's last run, on the source's folder. There is no "Not sure" list, which needs a fresh suggestion. Rules without layouts can be read there but not corrected by picking, since the first layout added would stop the first column being read; "Suggest from a folder" is offered instead. Nothing is written until Save, which replaces the rule file, so every source that uses it reads with the change at its next run.

Because that run removes requirements the rules no longer read, Save counts an edit that hasn't been counted and asks before saving one that reads fewer, and asks before replacing a change made to the file since the review opened. The check is the page's: `PUT /configs/{id}` still takes the last write.
