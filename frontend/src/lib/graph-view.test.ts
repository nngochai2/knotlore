import { describe, expect, it } from "vitest";

import { ApiError } from "@/api/http";
import {
  fitInside,
  graphErrorMessage,
  mergeSubgraph,
  placeNewNodes,
  relationshipTypes,
  removeEdge,
  replaceEdge,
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
  const edge = { ...node("e"), from_id: "a", to_id: "b" } as unknown as GraphEdge;
  const named = (source_doc: string | null, source_label: string | null) =>
    sourceDocName({ ...edge, source_doc, source_label });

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
