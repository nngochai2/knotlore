# 0017 — Graph page edge visual encoding: concrete colors/styles

## Status
Accepted. ADR-0042 (2026-12-06) replaces NVL with Cytoscape.js; this encoding is unchanged and is implemented in `frontend/src/lib/preview-graph.ts` (`edgeStyle`).

## Context
Spec §9 sketches the Graph page's edge encoding loosely ("edge style differs by origin (e.g. solid = explicit, dashed = extracted, colored = curated); orphaned: true edges rendered in warning color") but doesn't pin exact values. Issue #13's acceptance criteria require this to actually be implemented and visually distinguishable, so it needs to be resolved before #13 starts rather than left to whichever agent implements it. Resolved via `/grill-with-docs`.

## Decision
- `origin: explicit` — solid, neutral gray.
- `origin: extracted` — dashed, neutral gray (same hue family as explicit, since both are pipeline-derived; the dash is what signals "inferred").
- `origin: curated` — solid, blue (the one accent color — human-touched edges should visually pop against the two pipeline-derived origins).
- `orphaned: true` — solid, red. This overrides the origin color entirely regardless of what origin the edge has, since the orphan warning is the more urgent signal.

Rejected alternative: giving each origin its own distinct hue (gray/amber/blue + red for orphaned). Rejected because a 4-color palette leaves less contrast for orphaned-red against extracted-amber at a glance — restricting origin to one hue (gray) + one accent (blue) keeps red unambiguous as the only warning color on the canvas.

## Consequences
- Edge styling in #13 (Cytoscape.js since ADR-0042; `edgeStyle` in `frontend/src/lib/preview-graph.ts` already does this) must apply the orphaned-red override in code as a check that short-circuits before origin-based styling, not as a fourth parallel case.
- Any future addition to the `origin` enum (spec §5 lists exactly `extracted`/`explicit`/`curated`, closed set) should revisit this ADR rather than silently reusing gray/blue.

## Amendment (2026-12-25)
- Spec §9 no longer starts the Graph page from a search: it opens on the overview, the most-connected nodes up to a server cap (#142). The edge encoding above is unchanged and applies to the overview as to a search result. How the edge *labels* read on a busy view is #143.

## Amendment (2026-12-25, #143)
- **Relationship names can be turned off.** On a busy view the type labels on edges overlap, so the Graph page's legend and the Rules preview each get a "Relationship names" checkbox (default on). Off hides the label on every edge; node labels stay.
- **The edge being worked on keeps its name.** While names are off, a selected edge, and the edges of a selected node, still show theirs. The edge panel is unchanged.
- It is a style-layer switch: an `edge.nameless` class in `graphStyle`, set by `syncEdgeNames` in `frontend/src/lib/graph-style.ts`. Colours and line styles above are unchanged, so labels keep the theme's text colour in light and dark mode. The setting is page state, kept until a reload (#141).
