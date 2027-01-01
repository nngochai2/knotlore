import { describe, expect, it } from "vitest";

import { documentName, hasDocumentsTab, latestRunNotice, requirementCount } from "@/lib/documents";

describe("a document's name", () => {
  it("is split into its folder and its file", () => {
    expect(documentName("billing/eu/Invoices.docx", "1")).toEqual({ folder: "billing/eu/", name: "Invoices.docx" });
    expect(documentName("Invoices.docx", "1")).toEqual({ folder: "", name: "Invoices.docx" });
  });

  it("says when none was recorded", () => {
    expect(documentName(null, "0123456789abcdef").name).toBe("Name not recorded (01234567)");
  });
});

describe("the latest run's notice", () => {
  it("is there for a run that left the list as it was", () => {
    expect(latestRunNotice("failed", "No such folder.")).toBe("The last run failed: No such folder.");
    expect(latestRunNotice("cancelled", null)).toMatch(/cancelled/);
    expect(latestRunNotice("running", null)).toMatch(/in progress/);
  });

  it("is not there after a completed run, or before any", () => {
    expect(latestRunNotice("completed", null)).toBeNull();
    expect(latestRunNotice(null, null)).toBeNull();
  });
});

it("lists documents only for sources that hold files", () => {
  expect(["docx", "obsidian", "azure_devops", "git"].map(hasDocumentsTab)).toEqual([true, true, false, false]);
});

it("counts requirements only where there was a reading to count", () => {
  expect(requirementCount(0, null)).toBe("—");
  expect(requirementCount(0, "2026-01-01")).toBe("0");
  expect(requirementCount(3, null)).toBe("3");
  expect(requirementCount(undefined, "2026-01-01")).toBe("—");
});
