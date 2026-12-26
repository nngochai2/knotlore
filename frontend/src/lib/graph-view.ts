/** What the Graph page's canvas holds (#13), and how searches, expansions and
 * corrections change it. Kept apart from Cytoscape so it can be tested.
 * Every edge in a view has both its nodes in it: Cytoscape rejects any other. */
import openapi from "../../openapi.json";
import { ApiError, apiErrorMessage, type Schemas } from "@/api/http";
import { docLabel } from "@/lib/job-status";
import { relationshipTypeName } from "@/lib/type-names";

export type GraphNode = Schemas["GraphNodeOut"];
export type GraphEdge = Schemas["GraphRelationshipOut"];
export type RelationshipType = Schemas["CreateRelationshipRequest"]["type"];
export type GraphView = { nodes: GraphNode[]; edges: GraphEdge[] };
export type Position = { x: number; y: number };

/** kg-schema's relationship types, read from the API's generated schema
 * rather than copied. */
export const relationshipTypes = openapi.components.schemas.CreateRelationshipRequest.properties.type
  .enum as RelationshipType[];

function byId<T extends { id: string }>(current: T[], next: T[]): T[] {
  const merged = new Map(current.map((item) => [item.id, item]));
  for (const item of next) merged.set(item.id, item);
  return [...merged.values()];
}

/** An edge's source document as the panel names it, or null for one that
 * came from no document. */
export function sourceDocName({ source_doc, source_label }: GraphEdge): string | null {
  return source_doc === null ? null : docLabel({ doc_id: source_doc, label: source_label });
}

/** An edge as the canvas draws it: labelled with its type's plain name. */
export function edgeData({ id, from_id, to_id, type }: GraphEdge) {
  return { id, source: from_id, target: to_id, label: relationshipTypeName(type) };
}

/** "Login depends on Accounts", for naming an edge in a sentence. */
export function edgeSentence(from: string, { type }: GraphEdge, to: string): string {
  return `${from} ${relationshipTypeName(type)} ${to}`;
}

export function mergeSubgraph(view: GraphView, subgraph: { nodes: GraphNode[]; relationships: GraphEdge[] }): GraphView {
  return { nodes: byId(view.nodes, subgraph.nodes), edges: byId(view.edges, subgraph.relationships) };
}

/** The notice over a cut overview (#142), or null when the view holds the
 * whole graph. `shown` is the nodes drawn now; `kept` is how many the overview
 * first drew, so expanded nodes are counted but named as such. */
export function overviewNotice(shown: number, kept: number, total: number): string | null {
  if (shown >= total) return null;
  const count = (n: number) => n.toLocaleString("en-US");
  if (shown <= kept) return `Showing the ${count(shown)} most-connected of ${count(total)} nodes. Search to find others.`;
  return `Showing ${count(shown)} of ${count(total)} nodes: the ${count(kept)} most-connected, and what you expanded. Search to find others.`;
}

export function upsertEdge(view: GraphView, edge: GraphEdge): GraphView {
  const shown = new Set(view.nodes.map((n) => n.id));
  if (!shown.has(edge.from_id) || !shown.has(edge.to_id)) return view;
  return { nodes: view.nodes, edges: byId(view.edges, [edge]) };
}

export function removeEdge(view: GraphView, edgeId: string): GraphView {
  return { nodes: view.nodes, edges: view.edges.filter((e) => e.id !== edgeId) };
}

/** A retype gives the edge a new id (Neo4j can't change a type). */
export function replaceEdge(view: GraphView, oldId: string, edge: GraphEdge): GraphView {
  return upsertEdge(removeEdge(view, oldId), edge);
}

/** The selected node ids, oldest first: the order a new edge runs in. */
export function selectNode(selected: string[], id: string, additive: boolean): string[] {
  if (!additive) return [id];
  return selected.includes(id) ? selected.filter((s) => s !== id) : [...selected, id];
}

const RING_RADIUS = 160;
/** The least arc between two new nodes on a ring. */
const RING_GAP = 70;

/** Positions for nodes joining a drawn graph, so the ones already there don't
 * move: fanned out around whichever drawn node each is linked to, on the side
 * facing away from the rest of the graph. */
export function placeNewNodes(
  drawn: ReadonlyMap<string, Position>,
  newIds: string[],
  edges: GraphEdge[],
): Map<string, Position> {
  const fans = new Map<string | null, string[]>();
  for (const id of newIds) {
    const link = edges.find((e) => (e.from_id === id && drawn.has(e.to_id)) || (e.to_id === id && drawn.has(e.from_id)));
    const anchor = link ? (link.from_id === id ? link.to_id : link.from_id) : null;
    fans.set(anchor, [...(fans.get(anchor) ?? []), id]);
  }

  const middle = { x: 0, y: 0 };
  for (const { x, y } of drawn.values()) {
    middle.x += x / drawn.size;
    middle.y += y / drawn.size;
  }

  const placed = new Map<string, Position>();
  for (const [anchor, ids] of fans) {
    const center = (anchor === null ? undefined : drawn.get(anchor)) ?? middle;
    const outward = { x: center.x - middle.x, y: center.y - middle.y };
    // A node in the middle has no far side: use the whole circle.
    const central = Math.hypot(outward.x, outward.y) < 1;
    const step = central ? (2 * Math.PI) / ids.length : Math.min(Math.PI / 4, Math.PI / Math.max(ids.length - 1, 1));
    const start = central ? Math.PI / 6 : Math.atan2(outward.y, outward.x) - (step * (ids.length - 1)) / 2;
    const radius = Math.max(RING_RADIUS, RING_GAP / step);
    ids.forEach((id, i) => {
      const angle = start + step * i;
      placed.set(id, { x: center.x + radius * Math.cos(angle), y: center.y + radius * Math.sin(angle) });
    });
  }
  return placed;
}

export type Insets = { top: number; right: number; bottom: number; left: number };

/** The zoom and pan that centre a graph's bounding box in the part of the
 * canvas the overlays leave free. */
export function fitInside(
  box: { x1: number; y1: number; w: number; h: number },
  size: { width: number; height: number },
  insets: Insets,
  maxZoom: number,
): { zoom: number; pan: Position } {
  const width = size.width - insets.left - insets.right;
  const height = size.height - insets.top - insets.bottom;
  const zoom = Math.min(maxZoom, width / Math.max(box.w, 1), height / Math.max(box.h, 1));
  return {
    zoom,
    pan: {
      x: insets.left + (width - zoom * box.w) / 2 - zoom * box.x1,
      y: insets.top + (height - zoom * box.h) / 2 - zoom * box.y1,
    },
  };
}

export type Viewport = { zoom: number; pan: Position };

/** The smallest change to the view that puts `box`, in canvas pixels as drawn
 * now, clear of the insets, or null if it already is. It zooms only when the
 * box is too big for the space, and never moves a node. */
export function bringIntoView(
  box: { x1: number; y1: number; w: number; h: number },
  { zoom, pan }: Viewport,
  size: { width: number; height: number },
  insets: Insets,
): Viewport | null {
  const free = { width: size.width - insets.left - insets.right, height: size.height - insets.top - insets.bottom };
  const scale = Math.min(1, free.width / Math.max(box.w, 1), free.height / Math.max(box.h, 1));
  const middle = { x: box.x1 + box.w / 2, y: box.y1 + box.h / 2 };
  // How far the box, scaled about its middle, has to slide to be inside.
  const slide = (center: number, length: number, start: number, room: number) =>
    Math.max(start - (center - length / 2), Math.min(0, start + room - (center + length / 2)));
  const dx = slide(middle.x, box.w * scale, insets.left, free.width);
  const dy = slide(middle.y, box.h * scale, insets.top, free.height);
  if (scale === 1 && dx === 0 && dy === 0) return null;
  return {
    zoom: zoom * scale,
    pan: { x: pan.x * scale + middle.x * (1 - scale) + dx, y: pan.y * scale + middle.y * (1 - scale) + dy },
  };
}

/** Whether two views look the same: nobody has panned or zoomed in between. */
export function sameViewport(a: Viewport, b: Viewport): boolean {
  return Math.abs(a.zoom - b.zoom) < 0.001 && Math.abs(a.pan.x - b.pan.x) < 0.5 && Math.abs(a.pan.y - b.pan.y) < 0.5;
}

/** A colour per entity type on the canvas. Hues step by the golden angle, so
 * types stay apart and each keeps its colour as later ones arrive. Red is
 * left out: on this canvas it means orphaned (ADR-0017). */
export function typeColors(nodes: GraphNode[]): Map<string, string> {
  const colors = new Map<string, string>();
  for (const { type } of nodes) {
    if (type !== null && !colors.has(type)) {
      const hue = 30 + (Math.round(185 + colors.size * 137.5) % 300);
      colors.set(type, `hsl(${hue}, 58%, 55%)`);
    }
  }
  return colors;
}

export function graphErrorMessage(error: unknown): string {
  // The 503's detail is the driver's own message: hosts, ports and error codes.
  if (error instanceof ApiError && error.status === 503) {
    return "The graph database isn't reachable. Check that Neo4j is running, then try again.";
  }
  return apiErrorMessage(error);
}
