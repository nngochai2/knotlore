import { describe, expect, it } from "vitest";

import { completedSummary, docLabel, failedJobWayOn, jobBadge, outcomeCounts, STATUS_STYLES } from "@/lib/job-status";

const doc = {
  doc_id: "7047ac7c6991f752",
  outcome: "updated" as const,
  error: null,
  warning: null,
  label: null,
  unread: null,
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

const counts = (some: Partial<ReturnType<typeof outcomeCounts>> = {}) => ({
  updated: 0,
  skipped: 0,
  removed: 0,
  failed: 0,
  ...some,
});

describe("outcomeCounts", () => {
  it("counts a job's documents by outcome", () => {
    const docs = (["updated", "failed", "updated", "skipped"] as const).map((outcome) => ({ ...doc, outcome }));
    expect(outcomeCounts(docs)).toEqual(counts({ updated: 2, skipped: 1, failed: 1 }));
  });

  it("is all zeros for a job with no documents", () => {
    expect(outcomeCounts([])).toEqual(counts());
  });
});

describe("completedSummary", () => {
  it("is a failure when every document failed", () => {
    expect(completedSummary(counts({ failed: 2 }))).toEqual({
      tone: "failed",
      counts: "0 updated",
      failed: "2 failed",
    });
  });

  it("is partial when only some documents failed", () => {
    expect(completedSummary(counts({ updated: 1, skipped: 1, removed: 1, failed: 1 }))).toEqual({
      tone: "partial",
      counts: "1 updated, 1 skipped, 1 removed",
      failed: "1 failed",
    });
  });

  it("is ok when nothing failed", () => {
    expect(completedSummary(counts({ updated: 2 }))).toEqual({ tone: "ok", counts: "2 updated", failed: null });
  });

  it("warns when the job found no documents", () => {
    expect(completedSummary(counts())).toEqual({ tone: "empty", counts: "no documents found", failed: null });
  });

  it("is ok when every document was unchanged", () => {
    expect(completedSummary(counts({ skipped: 2 })).tone).toBe("ok");
  });
});

describe("jobBadge", () => {
  it("is styled as a failure when every document failed", () => {
    expect(jobBadge("completed", counts({ failed: 2 }))).toEqual({ text: "all failed", style: STATUS_STYLES.failed });
  });

  it("is a warning when only some documents failed", () => {
    expect(jobBadge("completed", counts({ updated: 1, failed: 1 }))).toEqual({
      text: "some failed",
      style: "bg-[var(--warn-soft)] text-[var(--warn)]",
    });
  });

  it("stays completed when nothing failed", () => {
    const completed = { text: "completed", style: STATUS_STYLES.completed };
    expect(jobBadge("completed", counts({ updated: 1, skipped: 1, removed: 1 }))).toEqual(completed);
  });

  it("is a warning when no documents were found", () => {
    expect(jobBadge("completed", counts())).toEqual({
      text: "no documents",
      style: "bg-[var(--warn-soft)] text-[var(--warn)]",
    });
  });

  it("shows the plain status when the outcomes aren't known", () => {
    const completed = { text: "completed", style: STATUS_STYLES.completed };
    expect(jobBadge("completed", null)).toEqual(completed);
    expect(jobBadge("completed")).toEqual(completed);
  });

  it("leaves a job that isn't completed alone, whatever its documents did", () => {
    for (const status of ["pending", "running", "failed", "cancelled"] as const) {
      expect(jobBadge(status, counts({ failed: 1 }))).toEqual({ text: status, style: STATUS_STYLES[status] });
    }
  });
});

describe("failedJobWayOn (#139)", () => {
  it("offers Change folder when the folder wasn't found", () => {
    expect(failedJobWayOn({ status: "failed", error_code: "source_not_found" })).toBe("change_folder");
  });

  it("offers to confirm an empty folder", () => {
    expect(failedJobWayOn({ status: "failed", error_code: "empty_source" })).toBe("confirm_empty");
  });

  it("offers nothing for any other job", () => {
    expect(failedJobWayOn({ status: "failed", error_code: null })).toBeNull();
    expect(failedJobWayOn({ status: "completed", error_code: null })).toBeNull();
  });
});
