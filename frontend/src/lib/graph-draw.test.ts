/** Coming back to the Graph page finds the canvas as it was left (#164).
 * Cytoscape runs headless here: no DOM, but real positions and viewport. */
import cytoscape from "cytoscape";
import { describe, expect, it } from "vitest";

import { drawView, rememberLayout } from "@/lib/graph-draw";
import type { GraphEdge, GraphNode, GraphView } from "@/lib/graph-view";

const node = (id: string): GraphNode => ({
  id,
  name: id,
  type: "NOTE",
  origin: "extracted",
  rule_id: null,
  source_doc: null,
  properties: {},
});
const view: GraphView = { nodes: [node("a"), node("b")], edges: [] };
const canvas = () => cytoscape({ headless: true, styleEnabled: true });

/** A canvas the user arranged and zoomed, then left. */
function left() {
  const cy = canvas();
  drawView(cy, view, null);
  cy.getElementById("a").position({ x: 10, y: 20 });
  cy.getElementById("b").position({ x: 300, y: -40 });
  cy.viewport({ zoom: 0.5, pan: { x: 7, y: 9 } });
  return rememberLayout(cy, 1);
}

describe("drawView", () => {
  it("lays out a view opened for the first time", () => {
    expect(drawView(canvas(), view, null)).toBe("layout");
  });

  it("puts an unchanged view back exactly, with nothing to lay out or fit", () => {
    const remembered = left();
    const cy = canvas();
    expect(drawView(cy, view, remembered)).toBeNull();
    expect(rememberLayout(cy, 1)).toEqual(remembered);
  });

  // The window was resized while the user was away, or is being resized now.
  const desktop = { width: 1200, height: 700 };
  const restoredAt = (size: { width: number; height: number }, from = desktop) => {
    const remembered = { ...left(), ...from };
    const cy = canvas();
    return { next: drawView(cy, view, remembered, size), cy, remembered };
  };

  it("keeps the user's zoom and pan when the canvas size changes a little", () => {
    const { next, cy, remembered } = restoredAt({ width: 1190, height: 690 });
    expect(next).toBeNull();
    expect(cy.zoom()).toBe(remembered.zoom);
    expect(cy.pan()).toEqual(remembered.pan);
  });

  it("refits for a phone-sized canvas, and back, without moving the nodes", () => {
    const phone = { width: 390, height: 650 };
    for (const [from, to] of [[desktop, phone], [phone, desktop]]) {
      const { next, cy, remembered } = restoredAt(to!, from);
      expect(next).toBe("fit");
      expect(rememberLayout(cy, 1).positions).toEqual(remembered.positions);
    }
  });

  // At zoom 0.5 the nodes are drawn at (12, 19) and (157, -11).
  it("refits when the new size would leave no node in view", () => {
    expect(restoredAt({ width: 1200, height: 10 }).next).toBe("fit");
  });

  it("leaves a view the user had panned off the graph where it is", () => {
    const remembered = { ...left(), ...desktop, pan: { x: -5000, y: -5000 } };
    expect(drawView(canvas(), view, remembered, { width: 1190, height: 700 })).toBeNull();
  });

  it("leaves the known nodes where they were when newer data adds one", () => {
    const remembered = left();
    const cy = canvas();
    expect(drawView(cy, { nodes: [...view.nodes, node("c")], edges: [] }, remembered)).toBe("fit");
    expect(cy.getElementById("a").position()).toEqual({ x: 10, y: 20 });
    expect(cy.getElementById("b").position()).toEqual({ x: 300, y: -40 });
  });

  // Neo4j gives a deleted relationship's id to the next one created, and
  // Cytoscape can't change an edge's ends in place.
  it("redraws an edge whose id now belongs to another relationship", () => {
    const nodes = [node("a"), node("b"), node("c")];
    const edge = (from_id: string, to_id: string, type: string): GraphEdge => ({
      id: "e1",
      from_id,
      to_id,
      type,
      origin: "extracted",
      rule_id: null,
      source_doc: null,
      source_label: null,
      properties: {},
    });
    const cy = canvas();
    drawView(cy, { nodes, edges: [edge("a", "b", "USES")] }, null);
    drawView(cy, { nodes, edges: [edge("b", "c", "DEPENDS_ON")] }, null);
    expect(cy.edges().map((e) => e.data())).toEqual([{ id: "e1", source: "b", target: "c", label: "depends on" }]);
  });
});
