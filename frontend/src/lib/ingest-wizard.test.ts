import { describe, expect, it } from "vitest";

import { defaultSinks, openingStep, runAgainStep } from "./ingest-wizard";
import { SOURCE_TYPES, sourcePathHint } from "./registry";

describe("openingStep", () => {
  it("opens \"Run again\" (an instance in the URL) on Review & run", () => {
    expect(openingStep("8084")).toBe(4);
  });

  it("opens a fresh flow on Source", () => {
    expect(openingStep(null)).toBe(1);
  });
});

describe("runAgainStep, once the instance has loaded", () => {
  it("stays on Review & run when the instance has a config to reuse", () => {
    expect(runAgainStep({ last_config_id: "sample-vault" })).toBe(4);
  });

  it("goes to Path & config when there's no config yet, the one thing left to choose", () => {
    expect(runAgainStep({ last_config_id: null })).toBe(3);
  });

  it("goes back to Source when the instance no longer exists", () => {
    expect(runAgainStep(undefined)).toBe(1);
  });
});

describe("defaultSinks", () => {
  it("pre-selects the only sink there is", () => {
    expect(defaultSinks([{ value: "neo4j" }])).toEqual(["neo4j"]);
  });

  it("leaves the choice open when there are several", () => {
    expect(defaultSinks([{ value: "neo4j" }, { value: "chroma" }])).toEqual([]);
  });
});

describe("sourcePathHint", () => {
  it("says where the path is resolved, with an example, for every source type", () => {
    for (const { value } of SOURCE_TYPES) {
      expect(sourcePathHint(value)).toContain("machine running Knotlore");
      expect(sourcePathHint(value)).toContain("e.g.");
    }
  });

  it("gives a folder source its in-container sample path", () => {
    expect(sourcePathHint("obsidian")).toContain("/app/sample/vault");
    expect(sourcePathHint("docx")).toContain("/app/sample/sample_specs");
  });
});
