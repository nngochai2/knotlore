import { describe, expect, it } from "vitest";

import { ApiError } from "@/api/http";
import {
  bringIntoView,
  fitInside,
  graphErrorMessage,
  mergeSubgraph,
  overviewNotice,
  placeNewNodes,
  relationshipTypes,
  removeEdge,
  replaceEdge,
  sameViewport,
  selectNode,
  sourceDocName,
  typeColors,
  upsertEdge,
  type GraphEdge,
  type GraphNode,
  type GraphView,
} from "@/lib/graph-view";

function node(id: string, extra: Partial<GraphNode> = {}): GraphNode {
  return { id, type: "TASK", name: id, origin: "extracted", rule_id: null, source_doc: null, properties: {}, ...extra };
}

function edge(id: string, from_id: string, to_id: string, extra: Partial<GraphEdge> = {}): GraphEdge {
  return {
    id,
    from_id,
    to_id,
    type: "RELATES_TO",
    origin: "extracted",
    rule_id: null,
    source_doc: null,
    source_label: null,
    properties: {},
    ...extra,
  };
}

const view: GraphView = { nodes: [node("a"), node("b")], edges: [edge("1", "a", "b")] };
const ids = (v: GraphView) => [v.nodes.map((n) => n.id), v.edges.map((e) => e.id)];

describe("mergeSubgraph", () => {
  it("adds an expansion's neighbours without replacing what's shown", () => {
    const merged = mergeSubgraph(view, { nodes: [node("b"), node("c")], relationships: [edge("2", "b", "c")] });

    expect(ids(merged)).toEqual([
      ["a", "b", "c"],
      ["1", "2"],
    ]);
  });

  it("takes the server's newer copy of an element already shown", () => {
    const merged = mergeSubgraph(view, {
      nodes: [node("a", { name: "Renamed" })],
      relationships: [edge("1", "a", "b", { origin: "curated" })],
    });

    expect(merged.nodes[0]!.name).toBe("Renamed");
    expect(merged.edges[0]!.origin).toBe("curated");
  });
});

describe("edge corrections", () => {
  it("adds a created edge", () => {
    expect(ids(upsertEdge(view, edge("2", "b", "a")))[1]).toEqual(["1", "2"]);
  });

  it("updates in place an edge the API promoted rather than created", () => {
    const promoted = upsertEdge(view, edge("1", "a", "b", { origin: "curated" }));

    expect(promoted.edges).toEqual([edge("1", "a", "b", { origin: "curated" })]);
  });

  it("swaps a retyped edge for the one with the new id", () => {
    const retyped = replaceEdge(view, "1", edge("9", "a", "b", { type: "USES" }));

    expect(retyped.edges).toEqual([edge("9", "a", "b", { type: "USES" })]);
  });

  it("removes a deleted edge and keeps its nodes", () => {
    expect(ids(removeEdge(view, "1"))).toEqual([["a", "b"], []]);
  });
});

describe("selectNode", () => {
  it("replaces the selection on a plain click", () => {
    expect(selectNode(["a", "b"], "c", false)).toEqual(["c"]);
  });

  it("keeps the order nodes were added in with Ctrl/Cmd-click", () => {
    expect(selectNode(selectNode([], "b", true), "a", true)).toEqual(["b", "a"]);
  });

  it("drops a selected node on a second Ctrl/Cmd-click", () => {
    expect(selectNode(["a", "b"], "a", true)).toEqual(["b"]);
  });
});

describe("placeNewNodes", () => {
  const at = new Map([["a", { x: 100, y: 100 }]]);

  it("puts an expansion's new nodes apart, around the node they hang off", () => {
    const placed = placeNewNodes(at, ["b", "c"], [edge("1", "a", "b"), edge("2", "c", "a")]);

    expect([...placed.keys()]).toEqual(["b", "c"]);
    const [b, c] = [placed.get("b")!, placed.get("c")!];
    expect(Math.hypot(b.x - 100, b.y - 100)).toBeGreaterThan(80);
    expect(Math.hypot(b.x - c.x, b.y - c.y)).toBeGreaterThan(40);
  });

  it("leaves the nodes already placed where they are", () => {
    expect(placeNewNodes(at, ["b"], [edge("1", "a", "b")]).has("a")).toBe(false);
  });
});

describe("typeColors", () => {
  it("gives every entity type on the canvas its own colour, in order of appearance", () => {
    const colors = typeColors([node("a", { type: "RULE" }), node("b", { type: "FLOW" }), node("c", { type: "RULE" })]);

    expect([...colors.keys()]).toEqual(["RULE", "FLOW"]);
    expect(new Set(colors.values()).size).toBe(2);
  });

  it("keeps a type's colour as an expansion adds more types", () => {
    const before = typeColors([node("a", { type: "RULE" })]);
    const after = typeColors([node("a", { type: "RULE" }), node("b", { type: "DECISION" })]);

    expect(after.get("RULE")).toBe(before.get("RULE"));
  });

  it("leaves out a node with no kg-schema type", () => {
    expect(typeColors([node("a", { type: null })]).size).toBe(0);
  });
});

describe("relationshipTypes", () => {
  it("lists kg-schema's types from the API's own schema", () => {
    expect(relationshipTypes).toContain("DEPENDS_ON");
    expect(relationshipTypes).toContain("CHANGES");
  });
});

describe("sourceDocName", () => {
  const named = (source_doc: string | null, source_label: string | null) =>
    sourceDocName(edge("e", "a", "b", { source_doc, source_label }));

  it("names the source document by its label", () => {
    expect(named("7047ac7c6991f752", "Projects/API Gateway.md")).toBe("Projects/API Gateway.md");
  });

  it("falls back to the id when no label was recorded", () => {
    expect(named("7047ac7c6991f752", null)).toBe("7047ac7c6991f752");
  });

  it("drops the separator from a work item with an empty title", () => {
    expect(named("7047ac7c6991f752", "Work item 42: ")).toBe("Work item 42");
  });

  it("is null for an edge with no source document", () => {
    expect(named(null, null)).toBeNull();
  });
});

describe("graphErrorMessage", () => {
  it("says the graph database is unreachable on a 503", () => {
    expect(graphErrorMessage(new ApiError(503, { detail: "Neo4j is unavailable: Couldn't connect to …" }))).toBe(
      "The graph database isn't reachable. Check that Neo4j is running, then try again.",
    );
  });

  it("passes any other error's own message through", () => {
    expect(graphErrorMessage(new ApiError(404, { detail: "Relationship not found" }))).toBe("Relationship not found");
  });
});

describe("an edge whose nodes aren't shown", () => {
  it("is left out, so the canvas never gets a dangling edge", () => {
    expect(upsertEdge(view, edge("2", "a", "elsewhere"))).toEqual(view);
  });
});

describe("placeNewNodes, outward", () => {
  it("puts an expansion on the far side of its node from the rest of the graph", () => {
    const drawn = new Map([
      ["hub", { x: 0, y: 0 }],
      ["a", { x: 500, y: 0 }],
    ]);
    const edges = [edge("1", "a", "b"), edge("2", "a", "c"), edge("3", "a", "d")];

    const placed = placeNewNodes(drawn, ["b", "c", "d"], edges);

    for (const position of placed.values()) expect(position.x).toBeGreaterThan(500);
  });
});

describe("typeColors, next to the orphan warning", () => {
  it("never colours a node red", () => {
    const nodes = Array.from({ length: 13 }, (_, i) => node(`n${i}`, { type: `TYPE_${i}` }));

    for (const color of typeColors(nodes).values()) {
      const hue = Number(/hsl\((\d+),/.exec(color)![1]);
      expect(hue).toBeGreaterThanOrEqual(30);
      expect(hue).toBeLessThanOrEqual(330);
    }
  });
});

describe("fitInside", () => {
  const size = { width: 1000, height: 600 };
  const insets = { top: 50, right: 0, bottom: 50, left: 200 };

  it("centres the graph in the part of the canvas the overlays leave free", () => {
    // 800 x 500 free; a 400 x 100 graph zooms to the cap and sits in its middle.
    expect(fitInside({ x1: 0, y1: 0, w: 400, h: 100 }, size, insets, 1.5)).toEqual({
      zoom: 1.5,
      pan: { x: 300, y: 225 },
    });
  });

  it("zooms out until a large graph fits", () => {
    expect(fitInside({ x1: -800, y1: 0, w: 1600, h: 100 }, size, insets, 1.5)).toEqual({
      zoom: 0.5,
      pan: { x: 600, y: 275 },
    });
  });
});

describe("bringIntoView", () => {
  const size = { width: 1000, height: 600 };
  // Free: x 100 to 600, y 50 to 550.
  const insets = { top: 50, right: 400, bottom: 50, left: 100 };
  const viewport = { zoom: 2, pan: { x: 30, y: 40 } };

  it("leaves the view alone when the box is already clear", () => {
    expect(bringIntoView({ x1: 100, y1: 50, w: 500, h: 500 }, viewport, size, insets)).toBeNull();
  });

  it("pans just far enough to take a box out from under the right inset", () => {
    expect(bringIntoView({ x1: 450, y1: 200, w: 250, h: 100 }, viewport, size, insets)).toEqual({
      zoom: 2,
      pan: { x: -70, y: 40 },
    });
  });

  it("pans in from the left and the top", () => {
    expect(bringIntoView({ x1: 60, y1: 10, w: 200, h: 100 }, viewport, size, insets)).toEqual({
      zoom: 2,
      pan: { x: 70, y: 80 },
    });
  });

  it("zooms out only when the box can't fit, about its own middle", () => {
    const box = { x1: 100, y1: 200, w: 1000, h: 100 };
    const moved = bringIntoView(box, viewport, size, insets)!;
    expect(moved.zoom).toBe(1);
    // Each corner of the box, as drawn after the move.
    const drawn = (x: number, y: number) => ({
      x: ((x - viewport.pan.x) / viewport.zoom) * moved.zoom + moved.pan.x,
      y: ((y - viewport.pan.y) / viewport.zoom) * moved.zoom + moved.pan.y,
    });
    expect(drawn(100, 200)).toEqual({ x: 100, y: 225 });
    expect(drawn(1100, 300)).toEqual({ x: 600, y: 275 });
  });
});

describe("sameViewport", () => {
  const viewport = { zoom: 1.5, pan: { x: 10, y: -20 } };

  it("ignores rounding", () => {
    expect(sameViewport(viewport, { zoom: 1.5000001, pan: { x: 10.2, y: -20.2 } })).toBe(true);
  });

  it("notices a pan or a zoom", () => {
    expect(sameViewport(viewport, { zoom: 1.5, pan: { x: 40, y: -20 } })).toBe(false);
    expect(sameViewport(viewport, { zoom: 1.5, pan: { x: 10, y: 0 } })).toBe(false);
    expect(sameViewport(viewport, { zoom: 1.6, pan: { x: 10, y: -20 } })).toBe(false);
  });
});

describe("overviewNotice", () => {
  it("says how many of the nodes a cut overview shows", () => {
    expect(overviewNotice(500, 500, 1234)).toBe("Showing the 500 most-connected of 1,234 nodes. Search to find others.");
  });

  it("counts the nodes drawn after an expansion, not the ones first loaded", () => {
    expect(overviewNotice(512, 500, 1234)).toBe(
      "Showing 512 of 1,234 nodes: the 500 most-connected, and what you expanded. Search to find others.",
    );
  });

  it("has no notice when the view holds the whole graph", () => {
    expect(overviewNotice(40, 40, 40)).toBeNull();
    expect(overviewNotice(0, 0, 0)).toBeNull();
    expect(overviewNotice(1234, 500, 1234)).toBeNull();
  });
});
