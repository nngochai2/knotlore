/** Coming back to the Graph page finds the canvas as it was left (#164).
 * Cytoscape runs headless here: no DOM, but real positions and viewport. */
import cytoscape from "cytoscape";
import { describe, expect, it } from "vitest";

import { drawView, rememberLayout } from "@/lib/graph-draw";
import type { GraphNode, GraphView } from "@/lib/graph-view";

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

  it("leaves the known nodes where they were when newer data adds one", () => {
    const remembered = left();
    const cy = canvas();
    expect(drawView(cy, { nodes: [...view.nodes, node("c")], edges: [] }, remembered)).toBe("fit");
    expect(cy.getElementById("a").position()).toEqual({ x: 10, y: 20 });
    expect(cy.getElementById("b").position()).toEqual({ x: 300, y: -40 });
  });
});
