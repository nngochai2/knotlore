# 0047 — Responsive workspace navigation

## Status

Accepted (2026-12-27, Knotlore UI design lock v1). Amends the shell decisions in ADRs 0013, 0023, 0026 and 0033, and clarifies Graph restoration in ADR-0045.

## Context

Home is a destination people return to. The workspace needs room for a full-width graph, access to saved sources and a way to jump to a node or rule from any page. The desktop-only tab bar and separate entry page no longer cover these needs.

## Decision

- All routes share one React Router layout. The header holds the Home link, deployment host, workspace search, theme switch and Add source (`/ingest`). The labeled rail becomes bottom navigation at 760 px and below.
- Home (`/`), Graph (`/graph`), Rules (`/rules/:configId?`), Sources (`/instances` and `/instances/:id`) and Plugins (`/plugins`) keep their URLs. Sources is the navigation label for the Instance catalog. Existing source shortcuts still prefill Ingest.
- Workspace search combines routes with Instance names, config titles and the existing server node search. It navigates through the data router so the editor's leave guard still runs. Selecting a node opens its neighbourhood through the Graph loader.
- The theme follows the device until the user chooses a theme for this page session. Reload resets the override (ADR-0045).

## Consequences

Ordinary pages scroll between the controls. Graph fills the remaining workspace. It keeps positions and camera on return, refetches the view (#164) and fits the saved positions again if the workspace size changed. The graph and the Rules preview both redraw their colours when the theme changes.

The API, storage format and write behaviour stay the same.
