/** Putting a view's elements on the Graph page's canvas. */
import type cytoscape from "cytoscape";

import { edgeData, placeNewNodes, typeColors, type GraphView, type Position, type Viewport } from "@/lib/graph-view";
import { edgeStyle } from "@/lib/preview-graph";

/** Where the user left the canvas of one view (by the page's canvas key). */
export type Layout = Viewport & { key: number; width: number; height: number; positions: Record<string, Position> };

export function rememberLayout(cy: cytoscape.Core, key: number): Layout {
  const positions = Object.fromEntries(cy.nodes().map((n) => [n.id(), { ...n.position() }]));
  return { key, positions, width: cy.width(), height: cy.height(), zoom: cy.zoom(), pan: { ...cy.pan() } };
}

export type Size = { width: number; height: number };

/** Below this canvas width the overlays are laid out for a phone. */
export const PHONE_WIDTH = 640;

/** Whether a canvas going from one size to another has to be fitted again:
 * only when it becomes, or stops being, phone sized, or the change would take
 * every node out of view. Otherwise the user's zoom and pan stand (#164). */
export function needsRefit(cy: cytoscape.Core, from: Size, to: Size): boolean {
  if (from.width < PHONE_WIDTH !== to.width < PHONE_WIDTH) return true;
  const zoom = cy.zoom();
  const pan = cy.pan();
  const drawn = cy.nodes().map((node) => ({ x: node.position().x * zoom + pan.x, y: node.position().y * zoom + pan.y }));
  const anyInView = ({ width, height }: Size) =>
    drawn.some(({ x, y }) => x >= 0 && x <= width && y >= 0 && y <= height);
  return anyInView(from) && !anyInView(to);
}

/** Applies `view` to the canvas, leaving nodes already drawn where they are.
 * Says what the canvas has to do next: lay the whole graph out, or fit it to
 * take in new nodes. */
export function drawView(
  cy: cytoscape.Core,
  view: GraphView,
  remembered: Layout | null,
  size: Size = { width: cy.width(), height: cy.height() },
): "layout" | "fit" | null {
  const colors = typeColors(view.nodes);
  const wanted = new Set([...view.nodes, ...view.edges].map((item) => item.id));
  cy.elements()
    .filter((element) => !wanted.has(element.id()))
    .remove();

  const first = cy.nodes().empty();
  // On an empty canvas, what the user left of this view counts as drawn.
  const restored = first ? remembered : null;
  const drawn = new Map(
    restored
      ? view.nodes.flatMap((n) => {
          const position = restored.positions[n.id];
          return position ? [[n.id, position] as const] : [];
        })
      : cy.nodes().map((n) => [n.id(), { ...n.position() }] as const),
  );
  const fresh = view.nodes.filter((n) => !drawn.has(n.id));
  const placed = drawn.size === 0 ? undefined : placeNewNodes(drawn, fresh.map((n) => n.id), view.edges);

  cy.batch(() => {
    for (const node of view.nodes) {
      const color = node.type === null ? undefined : colors.get(node.type);
      const data = { id: node.id, label: node.name, ...(color && { color }) };
      const existing = cy.getElementById(node.id);
      // A copy: Cytoscape moves the object it's given.
      const position = drawn.get(node.id) ?? placed?.get(node.id);
      if (existing.empty()) cy.add({ group: "nodes", data, position: position && { ...position } });
      else existing.data(data);
    }
    for (const edge of view.edges) {
      const { line, color } = edgeStyle(edge);
      const data = edgeData(edge);
      let element = cy.getElementById(edge.id);
      // A reused id can name another relationship, and `data()` can't move an
      // edge's ends: draw it again.
      if (element.nonempty() && (["source", "target", "label"] as const).some((key) => element.data(key) !== data[key])) {
        element.remove();
        element = cy.getElementById(edge.id);
      }
      if (element.empty()) element = cy.add({ group: "edges", data });
      element.classes(`${line} ${color}`);
    }
  });

  if (drawn.size === 0) return "layout";
  // A desktop pan can leave the entire graph outside a phone's viewport.
  // Keep the node positions, but fit them to the new workspace.
  if (restored) cy.viewport({ zoom: restored.zoom, pan: { ...restored.pan } });
  if (restored && needsRefit(cy, restored, size)) return "fit";
  return fresh.length > 0 ? "fit" : null;
}
