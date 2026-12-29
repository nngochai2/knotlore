import { describe, expect, it } from "vitest";

import { edgeStyle, toPreviewGraph } from "@/lib/preview-graph";
import type { Schemas } from "@/api/http";

type Result = Schemas["ExtractionResultOut"];

function result(partial: Partial<Result>): Result {
  return { doc_id: "doc-1", content_hash: "h", entities: [], relationships: [], warnings: [], unread_tables: [], folder: null, ...partial };
}

function entity(id: string, type = "TASK", name = id): Result["entities"][number] {
  return { id, type, name, origin: "extracted", rule_id: null, properties: {} };
}

function rel(
  from_id: string,
  to_id: string,
  extra: Partial<Result["relationships"][number]> = {},
): Result["relationships"][number] {
  return {
    from_id,
    to_id,
    type: "RELATES_TO",
    origin: "extracted",
    rule_id: "cs-a",
    properties: {},
    from_name: null,
    to_name: null,
    ...extra,
  };
}

describe("toPreviewGraph", () => {
  it("turns each extracted entity into a node labelled by its name", () => {
    const graph = toPreviewGraph(result({ entities: [entity("e1", "REQUIREMENT", "BR-1")] }));

    expect(graph.nodes).toEqual([
      { id: "e1", label: "BR-1", type: "REQUIREMENT", stub: false, entity: entity("e1", "REQUIREMENT", "BR-1") },
    ]);
    expect(graph.edges).toEqual([]);
  });

  it("adds one stub node per endpoint that isn't in the preview's own entities", () => {
    const graph = toPreviewGraph(
      result({
        entities: [entity("e1")],
        relationships: [rel("e1", "elsewhere"), rel("e1", "elsewhere", { type: "MENTIONS" }), rel("e1", "other")],
      }),
    );

    const stubs = graph.nodes.filter((n) => n.stub);
    expect(stubs.map((n) => n.id)).toEqual(["elsewhere", "other"]);
    expect(stubs[0]).toEqual({ id: "elsewhere", label: "elsewhere", type: null, stub: true, entity: null });
  });

  it("labels a stub with the endpoint's name, keeping its id", () => {
    const graph = toPreviewGraph(
      result({
        entities: [entity("e1")],
        relationships: [
          rel("e1", "61e6f8ff245aa497", { from_name: "e1", to_name: "Billing Service" }),
          rel("9c1b7ac6c991f752", "e1", { from_name: "Payment Gateway", to_name: "e1" }),
        ],
      }),
    );

    expect(graph.nodes.filter((n) => n.stub).map((n) => [n.id, n.label])).toEqual([
      ["61e6f8ff245aa497", "Billing Service"],
      ["9c1b7ac6c991f752", "Payment Gateway"],
    ]);
  });

  it("gives parallel edges distinct ids", () => {
    const graph = toPreviewGraph(
      result({ entities: [entity("a"), entity("b")], relationships: [rel("a", "b"), rel("a", "b")] }),
    );

    expect(new Set(graph.edges.map((e) => e.id)).size).toBe(2);
    expect(graph.edges[0]).toMatchObject({ source: "a", target: "b", relationship: rel("a", "b") });
  });
});

describe("edgeStyle (ADR-0017)", () => {
  it("draws extracted edges dashed gray", () => {
    expect(edgeStyle(rel("a", "b"))).toEqual({ line: "dashed", color: "gray" });
  });

  it("draws explicit edges solid gray", () => {
    expect(edgeStyle(rel("a", "b", { origin: "explicit" }))).toEqual({ line: "solid", color: "gray" });
  });

  it("draws curated edges solid blue", () => {
    expect(edgeStyle(rel("a", "b", { origin: "curated" }))).toEqual({ line: "solid", color: "blue" });
  });

  it("draws orphaned edges solid red whatever their origin", () => {
    expect(edgeStyle(rel("a", "b", { properties: { orphaned: true } }))).toEqual({ line: "solid", color: "red" });
  });
});
