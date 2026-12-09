# 0003 — Entity/relationship vocabulary is seeded from NAA's real classifier, not the spec's placeholder

## Status
Accepted. Amended below (2026-12-09, #61) for kg-schema 1.3.0.

## Context
The original loom-spec (§5) proposed entity types `MODULE, SERVICE, API, DATABASE_TABLE, BUSINESS_TERM, CODING_CONVENTION, PATTERN` and relationship types `DEPENDS_ON, IMPLEMENTS, USES, CONNECTS_TO, FOLLOWS, VIOLATES`. Neither list matches what NAA's real, lifted classifier (ADR-0001) actually produces:

- **Real Obsidian note types** (`NAA/pipeline/src/config.py` — `SUBFOLDER_TYPE_MAP`/`TYPE_SIGNALS`): `ARCHITECTURE`, `CONVENTION`, `TASK`, `BUSINESS_TERM`, `NOTE`, `TAG`.
- **Real wikilink relationship inference** (`REL_KEYWORDS`): `DEPENDS_ON`, `EXTENDS`, `USES`, `CONNECTS_TO`, `IMPLEMENTS`, `RELATES_TO`, `FIXES`, `RESOLVES`, `CAUSED_BY`, `FOLLOWS`, `VIOLATES`, plus `LINKS_TO` (default) and `TAGGED_WITH` (tag-section links).
- **Real docx entity type**: just `BR` — specific to the user's current eInvoice project, not a generic Loom concept.

## Decision
- Entity types: seed the enum with the real Obsidian vocabulary (`ARCHITECTURE`, `CONVENTION`, `TASK`, `BUSINESS_TERM`, `NOTE`, `TAG`). Do **not** carry over `BR`, and do not adopt the spec's original placeholder list.
- Docx entity types: ship with **zero** defaults. The first docx rule file (BR-shaped or otherwise) requires its author to add its entity type to `schema.json` via a schema-version bump (per ADR-0002) — there is no generic `REQUIREMENT` fallback type.
- Relationship types: lift the full real set — all 12 wikilink-context-inferred types plus `LINKS_TO` and `TAGGED_WITH` — rather than the spec's trimmed 6-type list.

## Consequences
- The vocabulary is real from day one for Obsidian, but starts empty for docx — the second rule file authored (for any project) forces a conscious naming decision instead of inheriting `BR`'s project-specific meaning.
- `kg-schema/__init__.py`'s generated Python constants will need regenerating whenever `schema.json` changes; this is expected, not exceptional, workflow.

## Amendment (2026-12-09, #61)
`kg-schema` 1.3.0 adds three knowledge entity types that team vaults need and the Obsidian vocabulary above can't express. The bump is additive (ADR-0002), and nodes written under 1.2.0 stay valid.
- **`RULE`:** one business rule or invariant, with an optional `basis` property (`regulatory`, `business` or `technical`). `CONVENTION` stays a team's coding or working practice; regulatory and compliance intent had nowhere to live.
- **`FLOW`:** one end-to-end business process, linked to the rules and architecture it involves with the existing relationship types. Flows are the main entry points in legacy-system vaults and used to fall to `NOTE`.
- **`DECISION`:** one "why we did X" record, ADR style. ADR-0029 says the graph stores decisions and conventions, but there was no decision type.
- **No schema machinery for `basis`.** `schema.json` has no per-type property definitions and nothing reads them, so `basis` is documented in CONTEXT.md only. Frontmatter properties (#60) are what will set it, and #60 can decide whether to enforce its values.
- **Config types are validated on write.** Creating or updating an Obsidian config through the Configs API now checks the `subfolder_type_map` values and the `type_signals` keys against `kg-schema`'s enum. Before this, a vault config could map notes onto any string and the sink would write a label outside the contract, which ADR-0002 forbids. The check is deliberately not part of the config's JSON schema: the Configs API recognizes a saved file as an Obsidian config by whether it validates against that schema, so an enum there would make an already-saved config with an off-enum type disappear from the API rather than fail visibly. Such a config stays listed and readable, and fails when someone tries to save it. Preview runs and the CLI don't validate (they load the YAML as-is), so an off-enum type there still reaches the sink; that gap is not closed here.
- **No new relationship types,** and the sample project is unchanged, so `seed_graph.json` changes only in its `schema_version` strings.
