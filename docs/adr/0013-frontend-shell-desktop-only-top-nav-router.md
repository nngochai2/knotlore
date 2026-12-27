# 0013 — Frontend shell: desktop-only, top nav + react-router

## Status
Accepted. ADR-0042 (2026-12-06) replaces the Rules page's two-pane layout with a graph-primary one and NVL with Cytoscape.js; desktop-only still holds. Amended below (2026-12-06): the router is a data router. Amended by [ADR-0047](0047-responsive-workspace-navigation.md) (2026-12-27): the layout is responsive, and a header and rail replace the top nav.

## Context
Spec §9 fixes what each of the three pages (Ingest/Rules/Graph) contains but not how a user moves between them or what viewport the layout targets. Issue #10 is the frontend scaffold ticket — whatever it picks becomes load-bearing for #11/#13/#14, built as separate tickets (possibly separate agent sessions) on top of it. Resolved via `/grill-with-docs` before starting #10.

Spec §2 already rules out multi-tenancy and treats this as a single-user/small-team tool run from a workstation, which removes any mobile/tablet use case.

## Decision
- **Desktop-only.** No responsive breakpoints, no collapsed/hamburger nav. Design for a wide viewport; Graph's NVL canvas and Rules' two-pane layout both want the horizontal space.
- **Persistent top nav bar** with three tabs (Ingest / Rules / Graph), not a sidebar — a sidebar would permanently spend horizontal width the canvas-heavy pages want.
- **react-router**, with real URLs (`/ingest`, `/rules`, `/graph`) rather than in-memory tab state, so refresh/back-button/bookmarking behave normally.

## Consequences
- `frontend/src/App.tsx` (or equivalent) owns the router and the persistent top-nav shell; each page component owns its full body below the nav.
- No mobile testing/QA pass is required or expected for any frontend ticket.
- If a future requirement introduces a genuine mobile use case, this ADR should be revisited rather than pages growing ad hoc responsive CSS.

## Amendment (2026-12-06)
- **The router is a data router** (`createBrowserRouter`), with the top nav and `<main>` as a layout route, so a page can block navigation while it has unsaved edits (the Rules page does; ADR-0042's amendment). The URLs are unchanged.
