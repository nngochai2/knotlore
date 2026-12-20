import { describe, expect, it } from "vitest";

import { BLANK_INGEST_HREF, LANDING_CARDS, cardHref, ingestHref } from "./landing";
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

  it("offers each registered source once, in Ingest's order and under Ingest's names", () => {
    expect(LANDING_CARDS.map((c) => [c.sourceType, c.title])).toEqual(SOURCE_TYPES.map((s) => [s.value, s.label]));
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
