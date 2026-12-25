import cytoscape from "cytoscape";
import { describe, expect, it } from "vitest";

import { layoutIterations, layoutPreview } from "@/lib/preview-layout";

/** The shape of the sample work item previews: a few hubs sharing leaves. */
const EDGES = [
  ["issue", "file1"],
  ["commit1", "issue"],
  ["commit1", "file2"],
  ["commit1", "file3"],
  ["commit1", "file4"],
  ["commit2", "issue"],
  ["commit2", "file1"],
  ["commit1", "stub"],
] as const;

function graph(edges: readonly (readonly [string, string])[]) {
  const ids = [...new Set(edges.flat())];
  return cytoscape({
    headless: true,
    elements: [
      ...ids.map((id) => ({ group: "nodes" as const, data: { id } })),
      ...edges.map(([source, target], i) => ({ group: "edges" as const, data: { id: `e${i}`, source, target } })),
    ],
  });
}

function laidOut(width: number, height: number, edges: readonly (readonly [string, string])[] = EDGES) {
  const cy = graph(edges);
  layoutPreview(cy, { width, height });
  return cy.nodes().map((n) => ({ ...n.position() }));
}

const span = (values: number[]) => Math.max(...values) - Math.min(...values);

describe("layoutPreview", () => {
  it("lays the same preview out the same way every time", () => {
    expect(laidOut(900, 600)).toEqual(laidOut(900, 600));
  });

  it("takes the canvas's shape, wide or tall", () => {
    const wide = laidOut(1200, 400);
    expect(span(wide.map((p) => p.x))).toBeGreaterThan(span(wide.map((p) => p.y)));

    const tall = laidOut(400, 1200);
    expect(span(tall.map((p) => p.y))).toBeGreaterThan(span(tall.map((p) => p.x)));
  });

  it("stays inside the canvas, leaving room for labels at the edges", () => {
    for (const { x, y } of laidOut(900, 600)) {
      expect(x).toBeGreaterThanOrEqual(0);
      expect(x).toBeLessThanOrEqual(900 * 0.85);
      expect(y).toBeGreaterThanOrEqual(0);
      expect(y).toBeLessThanOrEqual(600 * 0.85);
    }
  });

  it("doesn't stretch the graph down a very tall canvas, where edge labels crowd nodes", () => {
    for (const { y } of laidOut(400, 1200)) expect(y).toBeLessThanOrEqual(400 * 1.2 * 0.85);
  });

  it("puts a pair side by side", () => {
    const [a, b] = laidOut(900, 600, [["a", "b"]]);
    expect(a!.y).toBe(b!.y);
    expect(a!.x).not.toBe(b!.x);
  });
});

describe("layoutIterations", () => {
  it("runs the full force layout on a small graph", () => {
    expect(layoutIterations(12)).toBe(1000);
    expect(layoutIterations(100)).toBe(1000);
  });

  it("gives a large graph fewer passes, but never fewer than a floor", () => {
    expect(layoutIterations(200)).toBe(250);
    expect(layoutIterations(500)).toBe(60);
    expect(layoutIterations(5000)).toBe(60);
  });
});
