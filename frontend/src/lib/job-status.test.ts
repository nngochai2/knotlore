import { describe, expect, it } from "vitest";

import { docLabel } from "@/lib/job-status";

const doc = {
  doc_id: "7047ac7c6991f752",
  outcome: "updated" as const,
  error: null,
  warning: null,
  label: null,
};

describe("docLabel", () => {
  it("names a job's document by its label", () => {
    expect(docLabel({ ...doc, label: "Projects/API Gateway.md" })).toBe("Projects/API Gateway.md");
  });

  it("falls back to the id when the result has no label", () => {
    expect(docLabel(doc)).toBe("7047ac7c6991f752");
  });

  it("drops the separator from a work item with an empty title", () => {
    expect(docLabel({ ...doc, label: "Work item 42: " })).toBe("Work item 42");
  });
});
