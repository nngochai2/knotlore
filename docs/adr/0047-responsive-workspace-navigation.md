# 0047 — Responsive workspace navigation

## Status

Accepted (2026-12-27, Knotlore UI design lock v1). Amends the shell decisions in ADRs 0013, 0023, 0026 and 0033, and clarifies Graph restoration in ADR-0045.

## Context

Home is a destination people return to. The workspace needs room for a full-width graph, access to saved sources and a way to jump to a node or rule from any page. The desktop-only tab bar and separate entry page no longer cover these needs.

## Decision

- All routes share one React Router layout. The header holds the Home link, deployment host, workspace search, theme switch and Add source (`/ingest`). The labeled rail becomes bottom navigation at 760 px and below.
- Home (`/`), Graph (`/graph`), Rules (`/rules/:configId?`), Sources (`/instances` and `/instances/:id`) and Plugins (`/plugins`) keep their URLs. Existing source shortcuts still prefill the wizard at `/ingest`.
- The UI calls an Instance a **Source**, everywhere a user reads it: the Sources page, "Add source", messages and errors. Code, the API, URLs and stored data keep "Instance" (`CONTEXT.md`). The wizard is titled "Add source", or "Run again" when an existing source is picked, and calls the kind of source its **Type**.
- Workspace search combines routes with Instance names, config titles and the existing server node search. It navigates through the data router so the editor's leave guard still runs. Selecting a node opens its neighbourhood through the Graph loader.
- The theme follows the device until the user chooses a theme for this page session. Reload resets the override (ADR-0045). A script in `index.html` sets it before the first paint.
- Ctrl/Cmd K opens search from anywhere but an open dialog or list, fields included. `/` opens it only outside a field.

## Consequences

Ordinary pages scroll between the controls. Graph fills the remaining workspace. It keeps node positions, zoom and pan on return and refetches the view (#164). A change of canvas size, on return or while open, fits the graph again only when the canvas becomes or stops being phone sized (under 640 px wide), or when no node would be left in view. The graph and the Rules preview both redraw their colours when the theme changes.

The API, storage format and write behaviour stay the same.
