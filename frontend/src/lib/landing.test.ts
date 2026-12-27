import { describe, expect, it } from "vitest";

import { BLANK_INGEST_HREF, LANDING_CARDS, cardHref, highlights, homeAction, ingestHref } from "./landing";
import { SINK_OPTIONS, SOURCE_TYPES } from "./registry";

describe("ingestHref", () => {
  it("pre-fills the source type and sinks Ingest reads from the URL", () => {
    expect(ingestHref("docx", ["neo4j"])).toBe("/ingest?source_type=docx&sinks=neo4j");
  });

  it("joins several sinks with commas, as Ingest splits them", () => {
    const params = new URLSearchParams(ingestHref("obsidian", ["neo4j", "chroma"]).split("?")[1]);
    expect(params.get("sinks")).toBe("neo4j,chroma");
  });
});

describe("the blank form link", () => {
  it("goes to Ingest with nothing pre-filled", () => {
    expect(BLANK_INGEST_HREF).toBe("/ingest");
  });
});

describe("LANDING_CARDS", () => {
  it("leads with the traceability source", () => {
    expect(LANDING_CARDS[0]?.sourceType).toBe("azure_devops");
  });

  it("offers each registered source once in the wizard's order with short Home titles", () => {
    expect(LANDING_CARDS.map((c) => c.sourceType)).toEqual(SOURCE_TYPES.map((s) => s.value));
    expect(LANDING_CARDS.map((c) => c.title)).toEqual(["Azure DevOps", "Word documents", "Obsidian vault"]);
  });

  it("only pre-fills registered sinks", () => {
    const sinks = new Set(SINK_OPTIONS.map((s) => s.value));
    for (const card of LANDING_CARDS) for (const sink of card.sinks) expect(sinks.has(sink)).toBe(true);
  });

  it("links each card to Ingest with its own source and sinks", () => {
    const docs = LANDING_CARDS.find((c) => c.sourceType === "docx")!;
    expect(cardHref(docs)).toBe("/ingest?source_type=docx&sinks=neo4j");
  });
});

describe("Home actions", () => {
  const sample = ["/sample/spec", "fixture:/sample/tracker"];

  it("only calls a populated, sample-only project a sample", () => {
    expect(homeAction(5, "/sample", sample)).toEqual({ title: "Explore sample", to: "/graph" });
    expect(homeAction(5, "/sample", [...sample, "/sample-copy/vault"]).title).toBe("Explore graph");
    expect(homeAction(5, "/sample", []).title).toBe("Explore graph");
    expect(homeAction(5, null, sample).title).toBe("Explore graph");
  });

  it("offers ingestion for an empty graph and keeps Graph accessible when the count is unknown", () => {
    expect(homeAction(0, "/sample", sample)).toEqual({ title: "Add source", to: "/ingest" });
    expect(homeAction(undefined, "/sample", sample)).toEqual({ title: "Explore graph", to: "/graph" });
  });
});

describe("Home graph links", () => {
  const node = (id: string, name: string, type: string | null, properties = {}) => ({ id, name, type, properties });

  it("chooses stable traceability links even if the overview order changes", () => {
    const nodes = [
      node("a", "Meeting", "NOTE"),
      node("b", "The system must…", "REQUIREMENT", { req_id: "QA07", private: "sensitive" }),
      node("c", "C33", "COMMIT"),
      node("d", "src/Review.ts", "SOURCE_FILE"),
      node("e", "C32", "COMMIT"),
    ];
    expect(highlights(nodes)).toEqual([
      { id: "b", label: "QA07", type: "REQUIREMENT" },
      { id: "e", label: "C32", type: "COMMIT" },
      { id: "d", label: "Review.ts", type: "SOURCE_FILE" },
    ]);
    expect(highlights([...nodes].reverse())).toEqual(highlights(nodes));
  });

  it("uses real names in sparse graphs and skips duplicate labels, paths and ID fallbacks", () => {
    expect(highlights([])).toEqual([]);
    const nodes = [
      node("a", "One", "NOTE", { req_id: "unrelated" }),
      node("b", "One", null),
      node("c", "c", "NOTE"),
      node("d", "/private/path", null),
      node("e", "src\\Two.ts", "SOURCE_FILE"),
    ];
    expect(highlights(nodes).map((item) => item.label)).toEqual(["Two.ts", "One"]);
  });
});
