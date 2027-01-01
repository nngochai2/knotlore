# 0023 — Landing page: pre-shell entry point, not a fourth nav tab

## Status
Accepted. Amended below (2026-12-06, #21) for Knotlore and v0.1. Amended by [ADR-0047](0047-responsive-workspace-navigation.md) (2026-12-27): Home sits inside the shared shell.

## Context
A landing/home page was proposed: navbar + hero + three cards (Obsidian→Graph, Documents→Graph, Documents→Vector) as an entry point ahead of the Ingest page. This appears to collide with ADR-0013 (persistent top nav with exactly three tabs: Ingest/Rules/Graph) and with spec §9's Ingest page, which is a single form (source picker × sink checkboxes), not three separate destinations. Resolved via `/grilling`.

## Decision
- The landing page sits **outside** the ADR-0013 shell, at `/`, with **no persistent top nav**. It is a one-time entry ramp for an already-oriented session, not a peer page to Ingest/Rules/Graph — the three-tab nav only appears once the user has landed on `/ingest`.
- **No scroll gate.** Hero copy and the cards are both visible in one normal-height page; the desktop-only, wide-viewport assumption (ADR-0013) means there's no need to gate content behind a scroll-to-reveal, which is a marketing-site pattern this internal tool doesn't need.
- **Navbar is branding only** (Loom name/logo), no nav links — it isn't a peer of the app shell's nav and shouldn't look like one.
- **Three cards are shortcuts, not an exhaustive menu.** They cover the three common source×sink combinations; a fourth plain "configure manually" link drops into the blank Ingest form for the combinations they don't cover (Obsidian→Vector, Obsidian→Both, Documents→Both).
- **Single click, whole card is the hit target.** Clicking a card navigates straight to `/ingest` with source and sink pre-filled — no intermediate confirm step, since nothing destructive happens before the user hits Run on the Ingest page itself.

## Consequences
- `frontend/src/pages/Landing.tsx` (or equivalent) is a standalone route, not rendered inside the shell component that owns the Ingest/Rules/Graph nav (ADR-0013's `App.tsx` shell).
- The Ingest page (issue #10) must accept pre-fill values (source type, sink selection) via route state or query params, since cards navigate into it with choices already made.
- If a future requirement makes the landing page something users return to mid-session (not just a one-time entry ramp), revisit the "outside the shell" decision rather than bolting a nav link on ad hoc.

## Amendment (2026-12-06, #21)
Knotlore's positioning (ADR-0027) and the v0.1 scope (ADR-0034) changed what the cards can offer: the vector sink is after v0.1, and v0.1's sources are Obsidian, docx and Azure DevOps (standing in for Jira and git history, which are deferred).
- **Branding:** the navbar is the "Knotlore" wordmark, as text.
- **One card per source, worded as what the graph gets from it,** the traceability source first: Azure DevOps project (work items, changesets and the files they changed), Word documents (called "Spec documents" until #213), Obsidian vault. The graph is the only sink, so the cards don't name it. They live in `frontend/src/lib/landing.ts`, and a test keeps them in step with the source registry.
- **The cards cover every source × sink combination in v0.1.** The plain link stays ("Or start from a blank form") for when more sources or sinks arrive.
- **A secondary row for someone who isn't starting an ingestion:** after `docker compose up` the sample project is already ingested, so plain links go to Instances ("See what the sample project ingested") and MCP / Plugins ("Connect your AI assistant").
- **Not one-time:** `/` always shows the landing page, with nothing stored to skip it, and the shell's "Knotlore" wordmark links back to it.
- **Pre-fill uses the query parameters Ingest already reads:** `/ingest?source_type=…&sinks=…`.

## Amendment (2026-12-27, Thread Home)

Home now shares the responsive shell (ADR-0047). The header's **Add source** replaces the extra blank-form link. **View all sources** moves beside the cards and **Connect assistant** moves to the hero. Keep the registered type order and prefill contract. Home uses the short card titles **Azure DevOps**, **Word documents** and **Obsidian vault**. The wizard keeps its existing type names.

The knot renders in Cobalt, remains complete while paused and starts still under reduced motion. Its links come from a small graph overview and use the same node navigation as workspace search. Prefer a requirement, a commit and a source file, with other named nodes filling any gaps. A missing preview leaves all other navigation available.

Use **Explore sample** only when the graph has nodes and every saved source is under the runtime's bundled sample directory. Use **Explore graph** for mixed or unknown workspaces and **Add source** when the graph is empty. The deployment host remains the workspace label.
