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
