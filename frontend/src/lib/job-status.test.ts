import { describe, expect, it } from "vitest";

import { completedSummary, docLabel, jobBadge, STATUS_STYLES } from "@/lib/job-status";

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

const docs = (...outcomes: ("updated" | "skipped" | "removed" | "failed")[]) =>
  outcomes.map((outcome, i) => ({ ...doc, doc_id: String(i), outcome }));

describe("completedSummary", () => {
  it("is a failure when every document failed", () => {
    expect(completedSummary(docs("failed", "failed"))).toEqual({
      tone: "failed",
      counts: "0 updated",
      failed: "2 failed",
    });
  });

  it("is partial when only some documents failed", () => {
    expect(completedSummary(docs("updated", "failed", "skipped", "removed"))).toEqual({
      tone: "partial",
      counts: "1 updated, 1 skipped, 1 removed",
      failed: "1 failed",
    });
  });

  it("is ok when nothing failed", () => {
    expect(completedSummary(docs("updated", "updated"))).toEqual({
      tone: "ok",
      counts: "2 updated",
      failed: null,
    });
  });

  it("says so when the job touched no document", () => {
    expect(completedSummary([])).toEqual({ tone: "ok", counts: "no changes", failed: null });
  });
});

describe("jobBadge", () => {
  it("is styled as a failure when every document failed", () => {
    expect(jobBadge("completed", docs("failed", "failed"))).toEqual({
      text: "all failed",
      style: STATUS_STYLES.failed,
    });
  });

  it("is a warning when only some documents failed", () => {
    expect(jobBadge("completed", docs("updated", "failed"))).toEqual({
      text: "some failed",
      style: "bg-[var(--warn-soft)] text-[var(--warn)]",
    });
  });

  it("stays completed when nothing failed, or there were no documents", () => {
    const completed = { text: "completed", style: STATUS_STYLES.completed };
    expect(jobBadge("completed", docs("updated", "skipped", "removed"))).toEqual(completed);
    expect(jobBadge("completed", [])).toEqual(completed);
  });

  it("shows the plain status when the outcomes aren't known", () => {
    expect(jobBadge("completed")).toEqual({ text: "completed", style: STATUS_STYLES.completed });
  });

  it("leaves a job that isn't completed alone, whatever its documents did", () => {
    for (const status of ["pending", "running", "failed", "cancelled"] as const) {
      expect(jobBadge(status, docs("failed"))).toEqual({ text: status, style: STATUS_STYLES[status] });
    }
  });
});
