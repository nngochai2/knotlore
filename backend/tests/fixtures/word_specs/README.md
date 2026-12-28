# A test set of varied Word specs (#180)

Word files whose requirements are known, to measure whether rules (hand-written, suggested or drafted by an assistant) read them. Everything in them is invented (ADR-0027).

| | Files | Requirements |
|---|---:|---:|
| `tuning/`, `tuning.expected.json` | 22 | 88 |
| `held_out/`, `held_out.expected.json` | 14 | 51 |

**Don't look at the held-out files while tuning rules or prompts.** That includes `held_out.py`, `held_out/` and `held_out.expected.json`, and it includes showing them to an assistant that drafts rules. Score them for the final measurement only: a rule fitted to them measures nothing.

`tuning/mixed_folder/` is one shared drive where each team writes requirements its own way.

## Layouts

Each file has one layout, and each layout is in both sets.

| Layout | What it is |
|---|---|
| `id-first` | A table with the ID in the first column |
| `id-later` | A table with the ID in a later column, sometimes after the text |
| `no-header` | A table with no header row |
| `number-column` | A row-number column before the ID |
| `merged-cells` | Section rows, or cells merged across columns or down rows |
| `empty-cells` | Rows with cells left empty, the text included |
| `several-prefixes` | One table with several ID prefixes |
| `table-per-requirement` | One small two-column table for each requirement |
| `headings` | Requirements as headings, with their text below |
| `numbered-paragraphs` | `3.2.1 The system shall…`, typed or numbered by Word |
| `lists` | List items that carry an ID |
| `inline-ids` | The ID inside a sentence |
| `two-layouts` | Two of the above in one file |
| `no-requirements` | None, though some tables have IDs: part numbers, change history, action items, error codes, test results |

Some requirements are not in English (`language` in the expected results).

## What counts as expected

- **ID:** as written. For a paragraph Word numbers itself, the number Word shows.
- **Text**, without the ID:
  - table: the requirement's text cell, not its title, category or owner; rows under one vertically merged ID are joined with a line break;
  - card (table per requirement): the statement's cell;
  - heading: the rest of the heading, then each paragraph below it, joined with line breaks;
  - numbered paragraph and list item: what follows the number or ID;
  - **except** `inline-ids`: the whole paragraph, ID and all, because there is nothing to cut at.
- A row with an ID and no text is a requirement with empty text (#179).
- A mention of a requirement is not one: traceability and test tables, change logs, "as set out in …".

## Scoring

`tests/word_specs_scorer.py` reports, per layout:

- **Found:** the share of expected requirements whose ID came out of the right document. Case, spaces, `-`, `_` and leading zeros don't count, so `br_1` and `BR01` match.
- **Wrong:** the share of what was extracted that isn't an expected requirement.
- **Wrong text:** the share of those found whose text differs (white space aside).

From `backend/`:

```bash
uv run --locked --extra dev python -m tests.word_specs_scorer               # suggest one draft for the whole set
uv run --locked --extra dev python -m tests.word_specs_scorer --by-layout   # one draft per layout
uv run --locked --extra dev python -m tests.word_specs_scorer --config rules.yml
```

Add `--set held_out` for the final measurement.

## Changing the set

The files are written by `tuning.py` and `held_out.py`. Edit those, then run

```bash
uv run --locked --extra dev python -m tests.fixtures.word_specs.build
```

and commit the result; `tests/test_word_specs.py` fails if the two differ. A change to a file makes earlier scores incomparable, so measure "before" again.

## Baseline: today's "Suggest from a folder"

Measured at `22db22f`, with each draft as it opens (unticked suggestions left out). "One draft" is what a user gets today by pointing at the whole folder; "per layout" is the best one-layout case, a folder holding only that layout's files.

| Layout | Tuning, one draft | Tuning, per layout | Held out, one draft | Held out, per layout |
|---|---|---|---|---|
| `id-first` | 36% | 36% | 0% | 100% |
| `id-later` | 0% | 33%, text all wrong | 0% | 0% |
| `no-header` | 0% | 0% | 0% | 100% |
| `number-column` | 0% | 0% | 0% | 0% |
| `merged-cells` | 0% | 0% | 0% | 0% |
| `empty-cells` | 0% | 80%, 1 of 4 texts wrong | 0% | 100%, 3 of 4 texts wrong |
| `several-prefixes` | 29% | 43% | 0% | 0% |
| `table-per-requirement` | 0% | 0% | 0% | 0% |
| `headings` | 0% | 0% | 0% | 0% |
| `numbered-paragraphs` | 0% | 0% | 0% | 0% |
| `lists` | 0% | 0% | 0% | 0% |
| `inline-ids` | 0% | 0% | 0% | 0% |
| `two-layouts` | 0% | 60% | 60%, 2 of 3 texts wrong | 60%, 2 of 3 texts wrong |
| `no-requirements`: wrong | none | 4 extracted, all wrong | none | 3 extracted, all wrong |
| **All: found** | **8%** (7 of 88) | **20%** (18 of 88) | **6%** (3 of 51) | **29%** (15 of 51) |
| **All: wrong** | 0% | 18% (4 of 22) | 0% | 17% (3 of 18) |
| **All: wrong text** | 0% | 22% (4 of 18) | 67% (2 of 3) | 33% (5 of 15) |
