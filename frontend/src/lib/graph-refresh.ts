import { ApiError } from "@/api/http";
import type { ViewCenter } from "@/lib/graph-load";
import type { GraphEdge, GraphNode, GraphView } from "@/lib/graph-view";

export type Fetched = { nodes: GraphNode[]; relationships: GraphEdge[]; truncated: boolean };

export type Fetchers = {
  fetchOverview: () => Promise<Fetched & { total_nodes: number }>;
  fetchSubgraph: (nodeId: string) => Promise<Fetched>;
  fetchDocument: (docId: string) => Promise<Fetched>;
};

/** What a view was made from: the overview (`center` null) or one node's
 * neighbourhood or one document, and the nodes expanded since. */
export type ViewSource = { center: ViewCenter | null; expanded: string[] };

export type Refreshed = {
  view: GraphView;
  truncated: boolean;
  overview: { shown: number; total: number } | null;
  expanded: string[];
};

const gone = (error: unknown) => error instanceof ApiError && error.status === 404;

/** A node's neighbourhood, or null when the node no longer exists. */
async function neighbourhood(fetch: Fetchers["fetchSubgraph"], nodeId: string): Promise<Fetched | null> {
  try {
    return await fetch(nodeId);
  } catch (error) {
    if (gone(error)) return null;
    throw error;
  }
}

const sameEnds = (a: GraphEdge, b: GraphEdge) => a.from_id === b.from_id && a.to_id === b.to_id && a.type === b.type;

/** The edge in `edges` that `edge` now is: the same ends and type, under the
 * same id if it can be. Ingestion writes a document's edges afresh, so an
 * unchanged one can come back under a new id, and Neo4j gives a deleted
 * edge's id to the next one created. */
function counterpart(edge: GraphEdge, edges: GraphEdge[]): GraphEdge | undefined {
  const same = edges.filter((e) => sameEnds(e, edge));
  return same.find((e) => e.id === edge.id) ?? same[0];
}

/** The items of `next`, those already drawn first and in their drawn order
 * (colours are handed out in order). `drawn` itself when nothing changed. */
function inDrawnOrder<T extends { id: string }>(drawn: T[], next: Map<string, T>): T[] {
  const ordered = drawn.flatMap((item) => next.get(item.id) ?? []);
  const known = new Set(drawn.map((item) => item.id));
  for (const item of next.values()) if (!known.has(item.id)) ordered.push(item);
  const unchanged =
    ordered.length === drawn.length && ordered.every((item, i) => JSON.stringify(item) === JSON.stringify(drawn[i]));
  return unchanged ? drawn : ordered;
}

/** Reads a view's data again. Returns null when the view was a neighbourhood
 * or a document that no longer exists. */
export async function refreshView(view: GraphView, source: ViewSource, api: Fetchers): Promise<Refreshed | null> {
  const overview = source.center === null ? await api.fetchOverview() : null;
  const center = source.center;
  const base =
    overview ??
    (typeof center === "string"
      ? await neighbourhood(api.fetchSubgraph, center)
      : await neighbourhood(api.fetchDocument, center!.document));
  if (!base) return null;
  const expansions = await Promise.all(source.expanded.map((id) => neighbourhood(api.fetchSubgraph, id)));
  const parts = [base, ...expansions.flatMap((part) => part ?? [])];

  const nodes = new Map(parts.flatMap((part) => part.nodes).map((n) => [n.id, n]));
  const edges = new Map(parts.flatMap((part) => part.relationships).map((e) => [e.id, e]));

  // An edge between two of the reads (the user connected two expansions, say)
  // is in neither, so ask at one of its ends before calling it gone.
  const covered = (e: GraphEdge) =>
    parts.some((part) => [e.from_id, e.to_id].every((id) => part.nodes.some((n) => n.id === id)));
  const unsure = view.edges.filter(
    (e) => nodes.has(e.from_id) && nodes.has(e.to_id) && !covered(e) && !counterpart(e, [...edges.values()]),
  );
  const ends = [...new Set(unsure.map((e) => e.from_id))];
  const around = new Map(
    await Promise.all(ends.map(async (id) => [id, await neighbourhood(api.fetchSubgraph, id)] as const)),
  );
  for (const edge of unsure) {
    const at = around.get(edge.from_id);
    if (!at) continue;
    const found = counterpart(edge, at.relationships);
    if (found) edges.set(found.id, found);
    // A cut-off answer can't say the edge is gone, but it mustn't displace an
    // edge just read under the same id.
    else if (at.truncated && !edges.has(edge.id)) edges.set(edge.id, edge);
  }

  const next = { nodes: inDrawnOrder(view.nodes, nodes), edges: inDrawnOrder(view.edges, edges) };
  return {
    view: next.nodes === view.nodes && next.edges === view.edges ? view : next,
    truncated: parts.some((part) => part.truncated),
    overview: overview && { shown: overview.nodes.length, total: overview.total_nodes },
    expanded: source.expanded.filter((_, i) => expansions[i] !== null),
  };
}

export type Selection = { nodes: string[]; edge: string | null };

/** The selection, less what `after` no longer holds. */
export function reselect(selection: Selection, before: GraphView, after: GraphView): Selection {
  const present = new Set(after.nodes.map((n) => n.id));
  const edge = before.edges.find((e) => e.id === selection.edge);
  return {
    nodes: selection.nodes.filter((id) => present.has(id)),
    edge: (edge && counterpart(edge, after.edges)?.id) ?? null,
  };
}
