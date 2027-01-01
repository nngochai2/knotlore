/** A view restored after switching tabs is read again (#164): newer data
 * shows, and what didn't change stays as it was. */
import { describe, expect, it, vi } from "vitest";

import { ApiError } from "@/api/http";
import { refreshView, reselect, type Fetched } from "@/lib/graph-refresh";
import type { GraphEdge, GraphNode } from "@/lib/graph-view";

const node = (id: string, name = id): GraphNode => ({
  id,
  name,
  type: "NOTE",
  origin: "extracted",
  rule_id: null,
  source_doc: null,
  properties: {},
});
const edge = (id: string, from_id: string, to_id: string, type = "USES"): GraphEdge => ({
  id,
  from_id,
  to_id,
  type,
  origin: "extracted",
  rule_id: null,
  source_doc: null,
  source_label: null,
  properties: {},
});
const found = (nodes: GraphNode[], relationships: GraphEdge[] = [], truncated = false): Fetched => ({
  nodes,
  relationships,
  truncated,
});

/** A server holding these neighbourhoods; a node with none is gone. */
function server(subgraphs: Record<string, Fetched>, overview = found([]), total = overview.nodes.length) {
  return {
    fetchOverview: vi.fn(async () => ({ ...overview, total_nodes: total })),
    fetchSubgraph: vi.fn(async (id: string) => {
      const subgraph = subgraphs[id];
      if (!subgraph) throw new ApiError(404, "Node not found");
      return subgraph;
    }),
    fetchDocument: vi.fn(async (id: string) => {
      const document = subgraphs[`document ${id}`];
      if (!document) throw new ApiError(404, "Nothing in the graph");
      return document;
    }),
  };
}

const view = { nodes: [node("a"), node("b")], edges: [edge("e1", "a", "b")] };
const overviewOf = { center: null, expanded: [] };

describe("refreshView", () => {
  it("shows newer data in a restored overview", async () => {
    const newer = found([node("a", "renamed"), node("b"), node("c")], [edge("e1", "a", "b"), edge("e2", "c", "a")]);
    const result = await refreshView(view, overviewOf, server({}, newer, 40));
    expect(result?.view).toEqual({ nodes: newer.nodes, edges: newer.relationships });
    expect(result?.overview).toEqual({ shown: 3, total: 40 });
  });

  it("keeps the very same view when the data is unchanged, in whatever order it arrives", async () => {
    const same = found([node("b"), node("a")], [edge("e1", "a", "b")]);
    const result = await refreshView(view, overviewOf, server({}, same));
    expect(result?.view).toBe(view);
  });

  it("keeps the order of what was already drawn, so colours stay", async () => {
    const newer = found([node("c"), node("b"), node("a")], [edge("e1", "a", "b")]);
    const result = await refreshView(view, overviewOf, server({}, newer));
    expect(result?.view.nodes.map((n) => n.id)).toEqual(["a", "b", "c"]);
  });

  it("reads a document's view again, and drops it once the document has nothing", async () => {
    const of = { center: { document: "d1" }, expanded: [] };
    const newer = found([node("a", "renamed"), node("b")], [edge("e1", "a", "b")]);

    expect((await refreshView(view, of, server({ "document d1": newer })))?.view.nodes[0].name).toBe("renamed");
    expect(await refreshView(view, of, server({}))).toBeNull();
  });

  it("reads a neighbourhood and everything expanded from it again", async () => {
    const api = server({
      a: found([node("a"), node("b")], [edge("e1", "a", "b")]),
      b: found([node("b"), node("c")], [edge("e2", "b", "c")], true),
    });
    const result = await refreshView(view, { center: "a", expanded: ["b"] }, api);
    expect(result?.view.nodes.map((n) => n.id)).toEqual(["a", "b", "c"]);
    expect(result).toMatchObject({ truncated: true, overview: null, expanded: ["b"] });
    expect(api.fetchOverview).not.toHaveBeenCalled();
  });

  it("forgets an expanded node that is gone", async () => {
    const api = server({ a: found([node("a")]) });
    const result = await refreshView(view, { center: "a", expanded: ["b"] }, api);
    expect(result?.view).toEqual({ nodes: [node("a")], edges: [] });
    expect(result?.expanded).toEqual([]);
  });

  it("says so when the node whose neighbourhood it was is gone", async () => {
    expect(await refreshView(view, { center: "a", expanded: [] }, server({}))).toBeNull();
  });

  it("fails when the graph can't be read", async () => {
    const api = server({});
    api.fetchSubgraph.mockRejectedValue(new ApiError(503, "down"));
    await expect(refreshView(view, { center: "a", expanded: [] }, api)).rejects.toThrow("down");
  });

  // An edge the user made between two expansions: neither one returns it.
  const apart = {
    nodes: [node("a"), node("b"), node("x"), node("y")],
    edges: [edge("e1", "a", "x"), edge("e2", "b", "y"), edge("made", "x", "y")],
  };
  const source = { center: "a", expanded: ["b"] };
  const halves = {
    a: found([node("a"), node("x")], [edge("e1", "a", "x")]),
    b: found([node("b"), node("y")], [edge("e2", "b", "y")]),
  };

  it("keeps an edge between two expansions that still exists", async () => {
    const api = server({ ...halves, x: found([node("x"), node("y")], [edge("made", "x", "y")]) });
    const result = await refreshView(apart, source, api);
    expect(result?.view).toBe(apart);
  });

  it("drops an edge between two expansions that no longer exists", async () => {
    const api = server({ ...halves, x: found([node("x")]) });
    const result = await refreshView(apart, source, api);
    expect(result?.view.edges.map((e) => e.id)).toEqual(["e1", "e2"]);
  });

  // Neo4j gives a deleted relationship's id to the next one created.
  const reused = edge("made", "b", "y", "DEPENDS_ON");
  const rewritten = { ...halves, b: found([node("b"), node("y")], [edge("e2", "b", "y"), reused]) };

  it("asks about an edge between expansions whose id another edge now holds", async () => {
    const api = server({ ...rewritten, x: found([node("x"), node("y")], [edge("e9", "x", "y")]) });
    const result = await refreshView(apart, source, api);
    expect(api.fetchSubgraph).toHaveBeenCalledWith("x");
    expect(result?.view.edges).toContainEqual(edge("e9", "x", "y"));
    expect(result?.view.edges).toContainEqual(reused);
  });

  it("never overwrites a freshly read edge with an old one a cut-off answer can't rule out", async () => {
    const api = server({ ...rewritten, x: found([node("x")], [], true) });
    const result = await refreshView(apart, source, api);
    expect(result?.view.edges.filter((e) => e.id === "made")).toEqual([reused]);
  });
});


describe("reselect", () => {
  it("keeps a selection that still exists", () => {
    expect(reselect({ nodes: ["a"], edge: "e1" }, view, view)).toEqual({ nodes: ["a"], edge: "e1" });
  });

  it("clears a selected node or edge that is gone", () => {
    const after = { nodes: [node("a")], edges: [] };
    expect(reselect({ nodes: ["a", "b"], edge: "e1" }, view, after)).toEqual({ nodes: ["a"], edge: null });
  });

  it("follows an edge that ingestion wrote again under a new id", () => {
    const after = { nodes: view.nodes, edges: [edge("e9", "a", "b")] };
    expect(reselect({ nodes: [], edge: "e1" }, view, after)).toEqual({ nodes: [], edge: "e9" });
  });

  it("doesn't move the selection to another relationship that took the edge's id", () => {
    const after = { nodes: [node("a"), node("b"), node("c")], edges: [edge("e1", "b", "c", "DEPENDS_ON")] };
    expect(reselect({ nodes: [], edge: "e1" }, view, after)).toEqual({ nodes: [], edge: null });
  });
});
