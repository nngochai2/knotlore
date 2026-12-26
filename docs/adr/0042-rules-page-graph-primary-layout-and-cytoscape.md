# 0042 — Rules page: graph-primary layout, Cytoscape.js instead of NVL, react-jsonschema-form

## Status
Accepted (2026-12-06). Implements #11. Amends ADR-0024 (layout, graph library, edge styling). ADR-0017's encoding is unchanged, but this ADR replaces its references to NVL.

## Context
ADR-0024 gave the Rules page a graph preview as a *tab* beside the table, rendered with NVL, with every edge drawn as `origin: extracted`. Before #11 was built:

- **The UI prototype's winning variant** (#11's comments, branch `prototype/loom-ui-flow`) has a graph-primary layout instead: the graph fills the page, the table is an on-demand drawer, and a rule's form slides over the graph. A follow-up session agreed this, but the amendment was never committed. ADR-0024 and spec §9 still described tabs.
- **NVL's license** allows it only with Neo4j Aura or Neo4j's commercial products. Knotlore is MIT-licensed and ships `neo4j:5-community` (ADR-0040).
- **Previews aren't all extracted.** An Obsidian preview carries `origin: explicit` wikilink edges, and those edges often point at notes outside the sample, so their endpoints aren't in the preview's entities.
- **Preview read only the saved config,** and nothing listed the samples to preview against.

Resolved in a `/grilling` session on 2026-12-06.

## Decision
- **Graph-primary layout.**
  - A toolbar holds the config picker, sample selector (fixture or upload), Preview and Save.
  - A narrow left rail lists the config's parts. Clicking one opens its form in a left slide-over panel over the graph, and the graph stays visible behind it.
  - Clicking a node or edge opens an inspect panel with its properties.
  - "View as table" opens a bottom drawer with the extracted entities and relationships and the `rule_id` of each.
  - One Preview click updates the graph and the table; nothing updates per keystroke. The resizable form/preview divider from #11's first comment went with the two-pane layout.
- **What the rail lists.**
  - A docx rule file shows "File settings", then each category signal and named extraction by `name`.
  - Obsidian and Azure DevOps configs have no rule lists, so they show one entry per top-level setting.
  - Each entry's form edits only its part of the config's JSON Schema.
- **Cytoscape.js draws the graph** (MIT, no dependencies, ships its own types), through a small wrapper of our own rather than the barely maintained `react-cytoscapejs`.
  - It has dashed and solid edges, click and multi-select, incremental add and remove, and a force layout (`cose`), which also covers the Graph page (#13).
  - Rejected: Sigma.js, which needs graphology plus a layout package and a custom WebGL program for dashed edges; React Flow, a node editor with no automatic layout; force-graph, which has more basic selection.
  - The page is lazy-loaded, so the other pages don't download Cytoscape or the form library.
- **Edges are styled by their actual origin** (ADR-0017): extracted dashed gray, explicit solid gray, curated solid blue, orphaned solid red.
- **Stub nodes.** A relationship endpoint the sample didn't produce becomes a muted node with a dotted outline, labelled with its id. Its inspect panel says it's another document's entity.
- **react-jsonschema-form generates the forms** (`@rjsf/core`, `@rjsf/validator-ajv8`).
  - Its default markup is styled with the app's theme variables in `rule-form.css`. `@rjsf/shadcn` was rejected: it expects shadcn's own colour tokens, which the app doesn't define.
  - The backend's schemas declare draft 2020-12 but use only keywords draft-07 shares, so the forms drop `$schema` and use rjsf's default ajv validator.
  - Errors show inline as the user types. The rail marks entries with errors, and Save stays disabled until there are none. The backend validates again on save and preview.
- **Rule ids** (ADR-0005). A rule's `id` is shown read-only. "+ Add" creates a rule with a generated id, `cs-` or `ne-` plus six random base36 characters. Deleting a rule asks first (ADR-0016).
- **Edits are a draft.** The page holds the whole edited config until Save writes it. Preview sends the draft, so it shows what the form says, not what's on disk.
  - The `data` field of `POST /configs/{id}/preview` carries the draft, validated as `PUT` validates; nothing is written.
  - `GET /configs/{id}/samples` lists the fixtures the config's adapter discovers.
  - Switching config or closing the tab with unsaved edits asks first.

## Consequences
- **An exception to ADR-0014:** the forms use react-jsonschema-form's markup, not `components/ui`, so `rule-form.css` styles that markup with the theme variables. ADR-0013, ADR-0014, ADR-0017 and ADR-0024 point here.
- `frontend` gains `cytoscape`, `@rjsf/core`, `@rjsf/utils` and `@rjsf/validator-ajv8`, and Vitest for its pure logic (`npm test`, run in CI). The lazy-loaded Rules chunk is about 270 KB gzipped.
- The Graph page (#13) should reuse Cytoscape.js and ADR-0017's `edgeStyle`. Spec §9's Graph page section was written in NVL terms; read those as Cytoscape.js equivalents.
- **Leaving through a top-nav link doesn't ask about unsaved edits** (closed by the amendment below). The app uses `BrowserRouter`, and React Router's navigation blocker needs a data router. Switching config and closing the tab do ask.
- **Saving rewrites the YAML** with the Configs API's dumper, so comments and quoting in a hand-written file are lost on the first save. The content round-trips; the formatting doesn't. This is spec §7's "byte-stably apart from formatting", made visible.
- If a schema starts using a 2020-12-only keyword (`$defs`, `prefixItems`, `unevaluated*`, `dependent*`), the forms need ajv's 2020 class.

## Amendment (2026-12-06)
- **Leaving with unsaved edits now asks first**, wherever the navigation comes from: a top-nav link, the config picker, or back/forward. The Rules page uses React Router's `useBlocker` with the shared confirm dialog (ADR-0016), so `App.tsx` moved from `BrowserRouter` to a data router (`createBrowserRouter`, the top nav as a layout route; ADR-0013 amended). Closing the tab still gets the browser's own prompt.

## Amendment (2026-12-25)
- **The Graph page (#13) opens on an overview, not an empty canvas** (#142). `GET /graph/overview` returns the most-connected nodes up to `KNOTLORE_GRAPH_OVERVIEW_NODES` (default 500), and the page says when it is cut. Search still opens a node's neighbourhood, and "Show overview" returns.
- **The force layout is cheaper on a big view.** `cose` runs on the main thread and its cost grows with the square of the node count, so `layoutPreview` cuts its passes from 1000 past 100 nodes (floor 60). At 500 nodes this took the page from about 7s to about 1.8s to draw in headless Chromium; the Rules preview, usually a few dozen nodes, is unchanged.

## Amendment (2026-12-26)
- **The Rules editor is also a side panel over the Ingest wizard** (#152). It moved out of `pages/Rules.tsx` into `components/rules-editor.tsx`; the Rules page and the panel (`components/rules-panel.tsx`) both show it. In the panel the toolbar names the config instead of offering the picker, and Save closes the panel, keeps the config selected in step 3 and refreshes the step's folder preview.
- **Closing the panel with unsaved edits asks first**, with the Rules page's dialog (ADR-0016): the close button, Escape and a click outside all go through it. Leaving the page from the panel asks too, through the editor's own `useBlocker`. The wizard stays mounted under the panel, so its state is never lost; the panel itself, like any open dialog, isn't kept for a later visit (ADR-0045).
- **Choosing a config on the Ingest page** is no longer a dropdown. Once source, destination and path are in, step 3 lists the source type's configs as cards (title, rule count from `GET /configs`' `rule_count`, when an Instance last used it) and previews the selected one against the user's folder: `POST /configs/{id}/preview` with `source_path` and an optional `document` runs the same dry run against the documents found there and adds a `folder` summary (the documents, entity counts by type). It writes nothing, and a missing, empty or unreadable folder gets a run's message and Docker hints (#122, #139). Folder sources only. With no config yet, step 3 offers to start from the source type's default rules (`GET /config-templates/{source_type}`, saved with `POST /configs`, named after the Instance) and opens them in the panel.

## Amendment (2026-12-26): guided questions and a readable summary
- **The settings rail is gone** (#155). It showed raw setting names, gave every setting the same weight and left rules as bare regexes. A throwaway prototype (branch `prototype/rules-ux`) compared three designs; the choice was guided questions ending on a readable summary. This replaces "What the rail lists" above.
- **Layout.** The toolbar and preview graph stay. The rail's place is a wider column holding either the questions or the summary, and the editor slide-over opens over the graph as before.
- **Guided questions** ask one essential setting per screen, in plain words, with its help, an example, a clickable progress bar and Back/Next. A new config opens on question 1: one made from the default rules (#152), a suggested draft (#153), or **Start over** on the summary. Start over asks the questions again about the current values; it resets nothing.
- **The summary** says what Knotlore will do in sentences, then "It will also…" for the other settings, each "Using the default" until changed. Every value is a chip that opens its editor. Rules read as sentences; a pattern is shown as a plain reading (`lib/pattern-reading.ts`), with the pattern itself on hover and in the editor. A pattern it can't read is shown as written. An existing config opens here.
- **The wording lives in the config schemas** on the backend: `title`, `description`, `x-question`, `x-example`, `x-essential`, `x-default-text`, `x-value-text`, `x-line` (how a rule reads), and the root `x-order` and `x-summary`. `x-group` marks an object whose properties are settings of their own. `x-choices` / `x-key-choices` are the types an editor offers; the page also holds Save to them. `x-suggestions` are offered beside whatever the config already has, and hold nothing back. None of them change what the backend validates.
- **No raw constant is shown.** Every enum and choice has a plain name in `x-value-text` / `x-key-text` (`DEPENDS_ON` reads "depends on"), used by the summary, the dropdowns, the fields per note type and the suggestions beside a draft. The YAML keeps the constant. Tests on both sides fail for a value without a name, or a constant in the rendered editor. The preview graph, its table and inspect panel, and the Ingest step's folder counts name types the same way (`lib/type-names.ts`). The Graph page still shows them as stored. The frontend renders what the schema says, and its tests use a snapshot of the schemas that `backend/tests/test_frontend_schema_fixture.py` keeps current.
- **Editors are still react-jsonschema-form,** one setting or rule at a time, so lists, maps, sign-in and code folders are structured fields, never raw JSON or YAML.
- **One editor everywhere:** the Rules tab and the Ingest wizard's side panel share it, and #153's suggestions stay beside it. Which question a config is on is page state (ADR-0045). Save and the unsaved-changes guard are unchanged.
