# 0043 — Obsidian adapter reads YAML frontmatter for type, status and properties

## Status
Accepted (2026-12-09). Implements #60. Extends ADR-0001 (the lifted NAA parser) and ADR-0004 (per-vault config); the NAA-format parity of ADR-0007 is unchanged.

## Context
The adapter read only NAA's custom header (a date line, `Status: #tag`, `Tags: [[…]]` in the first 25 lines). Obsidian's own Properties feature writes YAML frontmatter instead, so a vault built on it lost its types, statuses and properties, and the YAML lines stayed in the body, where they fed keyword classification and relationship inference. Found on a real team vault whose 108 notes all had frontmatter and no NAA header.

Resolved in a `/grilling` session on 2026-12-09.

## Decision
- **Parsing and `status` are always on.** A leading block whose first line is exactly `---` and which closes with `---` or `...` is stripped from the body before classification and link extraction. Only the type and the copied properties are config-driven, so a vault with no `frontmatter` section still gets its YAML out of the body and its `status` read. A block that is invalid YAML (including a timestamp like `2026-02-30` that YAML accepts and Python rejects), or not a mapping, is still stripped (Obsidian treats it as properties), yields no data, and never fails the document. The rule is strict about the opening line, so a note that opens with a horizontal rule `---` and has a later `---` loses the text between them.
- **Type precedence:** a mapped frontmatter type, then `subfolder_type_map`, then keyword signals, then `NOTE`. The frontmatter value is matched case-insensitively and trimmed against the config's `type_map`; a list, an unmapped value or a missing key falls through. `rule_id` is `frontmatter:<type_key>`.
- **Config:** one optional `frontmatter` object in the per-vault config (ADR-0004): `type_key` (default `type`), `type_map` (lowercase value → kg-schema entity type) and `property_keys`. Without it no type is read and no properties are copied. The Rules page form is schema-driven, so it shows a "Frontmatter" entry with no frontend change.
- **Status:** the frontmatter `status` (a string, number or date, kept as written, so `Done` rather than `#Done`; booleans are ignored, because YAML reads `status: no` as false) when present, otherwise the NAA header's. The key name is fixed until a vault needs another.
- **NAA header:** still read, from the text after the frontmatter, so a note can carry both. The created date comes only from the header.
- **Properties:** the configured keys are copied onto the entity under their own names. Values are coerced to what Neo4j stores: dates become ISO strings, a mixed list is stringified, and empty values, nested maps and non-finite floats (`.nan`, `.inf`) are dropped. Reserved names (the mandatory provenance properties, plus `id`, `name`, `subfolder`, `status`, `header_created_at`) are never copied, because the sink merges entity properties over the node.
- **Validated on write, as in ADR-0003's amendment:** `type_map` values must be kg-schema entity types, and `property_keys` must be identifiers and not reserved. These checks, the identifier pattern included, are in `validate_obsidian_config`, not in `OBSIDIAN_CONFIG_SCHEMA`, because the store recognizes a saved config by validating it against that schema.

## Consequences
- NAA-format notes without frontmatter produce exactly the output they did before; the golden snapshot is unchanged. Frontmatter behaviour has its own fixture vault, `backend/tests/fixtures/vault_frontmatter`, and config.
- Frontmatter `tags:` and wikilinks inside property values didn't become edges at first, because the block is stripped before link extraction. Added by the #71 amendment below.
- The sample project is unchanged.
- `RULE`'s optional `basis` (ADR-0003's amendment) needs nothing special: list `basis` in `property_keys` and it is copied like any property. Its three values aren't enforced; that stays open until a vault needs it.

## Amendment (#71): tags and property links become edges
Always on for any note with a frontmatter block, with no new config keys. A note without one produces exactly what it did before.
- **Tags:** `tags` or `tag`, as a list or a comma- or space-separated string, without a leading `#`. Each becomes a `TAGGED_WITH` edge to the note in the **tags folder** with that title, ignoring case; unlike a header `Tags:` link it never resolves to an ordinary note. A tag with no tag note is dropped, and a nested tag such as `project/alpha` isn't split.
- **Property links:** wikilinks in any property value (a string or a list of strings) except the type key and `status`. The type is the property's name, `_` and `-` read as spaces, matched through `rel_keywords`; otherwise `LINKS_TO`. A link to a missing note is dropped.
- Both carry `context: frontmatter:<key>` (`frontmatter:tags` for tags).
