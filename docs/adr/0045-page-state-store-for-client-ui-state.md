# 0045 — Page state: client UI state kept in memory until a reload

## Status
Accepted (2026-12-26). Implements #141. Sits beside ADR-0015, which covers server state. Amended by [ADR-0047](0047-responsive-workspace-navigation.md) (2026-12-27): the Graph page reads a restored view again (#164) and keeps its node positions, zoom and pan, and a theme override is page state.

## Context
Each page kept what the user chose or typed in component `useState`. React Router unmounts a page when the user moves to another tab, so coming back started it over: a half-filled Ingest wizard, the Graph page's view and search, the Rules page's config and preview. Server data already survived in the TanStack Query cache (ADR-0015); the user's own state didn't. #141 decided to keep that state until a reload, and nothing in `sessionStorage` or `localStorage`.

## Decision
- **One page-state store** (`frontend/src/lib/page-state.ts`): a `Map` in module memory, above the router. A reload re-runs the module, so it starts empty, and nothing is written to web storage. No new dependency.
- **`usePageState(key, initial)`** (`frontend/src/hooks/use-page-state.ts`) replaces `useState` for state worth keeping. It reads the store through `useSyncExternalStore` and writes to it directly, so an update that lands after the page unmounted (a mutation finishing, say) is there when the user comes back. `usePageRef` is the same for a `useRef`, and `useRestoredScroll` keeps a window scroll position.
- **Keys are scoped** by page, and by Instance or config where the state belongs to one: `graph.view`, `ingest.step`, `rules:<configId>.sample`, `instance:<id>.scroll`. One Instance's or config's state is never another's.
- **Server data stays in TanStack Query.** Page state holds the user's choices, not copies of server data, with two exceptions that are the user's own work: the Graph page's loaded view (with its expansions) and the Rules page's last preview. Where kept state depends on server data, it is checked when the page mounts:
  - A Rules preview shows only if the config data it was made from is still the saved config. A preview of edits discarded on leaving, or of a config changed since, is dropped.
  - A job being watched on Ingest is fetched again on return (TanStack's refetch on mount). Until that answer lands, a job that hadn't finished shows "Checking status…", not its old status.
- **Unsaved Rules edits are not kept.** The unsaved-changes guard (ADR-0042) still asks before leaving, and leaving discards them, as its dialog says.
- **A link with parameters starts fresh.** "Run again" (`/ingest?instance_id=`) drops the wizard the user left, tied to that history entry, so going back to the same entry keeps it.
- **Not kept:** open modal dialogs (the user closes them before leaving), anything typed into a credentials form, and the Graph canvas's node positions and zoom (it lays the restored view out again).

## Consequences
- A page that adds state worth keeping uses `usePageState` with a scoped key instead of `useState`; transient state (a hover, an open dropdown) stays in `useState`.
- The Graph page's restored view can be older than the graph: an ingest run while the user was away isn't in it until they open a view again ("Show overview" or a search).
- Tests render pages to HTML against the store (`src/pages/page-state.test.tsx`), since the frontend tests have no DOM; a reload is simulated by re-importing the modules.
