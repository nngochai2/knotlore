import type { DocStatus, JobStatus } from "@/api/jobs";

/** Shared pill styling for a job's status, used by the Instances list
 * (its last run's status) and an instance's job-history table. */
export const STATUS_STYLES: Record<JobStatus, string> = {
  completed: "bg-[var(--ok-soft)] text-[var(--ok)]",
  failed: "bg-[var(--fail-soft)] text-[var(--fail)]",
  cancelled: "bg-[var(--surface-2)] text-[var(--ink-muted)]",
  running: "bg-[var(--accent-soft)] text-[var(--accent-ink)]",
  pending: "bg-[var(--surface-2)] text-[var(--ink-muted)]",
};

/** A job result's document, by path or work item. Older results have no
 * label, and a work item with no title ends in the separator. */
export function docLabel(doc: DocStatus): string {
  return doc.label?.replace(/: $/, "") || doc.doc_id;
}

export interface CompletedSummary {
  /** "failed": every document failed; "partial": only some did. */
  tone: "ok" | "partial" | "failed";
  /** The outcomes that aren't failures, as "1 updated, 2 skipped". */
  counts: string;
  /** "3 failed", or null when nothing did. Separate so it can be styled. */
  failed: string | null;
}

/** What a completed job did. Its status says "completed" even when every
 * document failed, so the header has to be read from the outcomes. */
export function completedSummary(docs: DocStatus[]): CompletedSummary {
  if (docs.length === 0) return { tone: "ok", counts: "no changes", failed: null };
  const count = (outcome: DocStatus["outcome"]) => docs.filter((d) => d.outcome === outcome).length;
  const failed = count("failed");
  // "updated" shows even at zero: "0 updated" is the news when all failed.
  const counts = [`${count("updated")} updated`];
  for (const outcome of ["skipped", "removed"] as const) {
    if (count(outcome) > 0) counts.push(`${count(outcome)} ${outcome}`);
  }
  return {
    tone: failed === 0 ? "ok" : failed === docs.length ? "failed" : "partial",
    counts: counts.join(", "),
    failed: failed === 0 ? null : `${failed} failed`,
  };
}

/** A job's badge. A completed job with failures says so in words, not by
 * colour alone, by the same tones as the completed-job header. Without the
 * documents it shows the plain status. */
export function jobBadge(status: JobStatus, docs: DocStatus[] = []): { text: string; style: string } {
  const tone = status === "completed" ? completedSummary(docs).tone : "ok";
  if (tone === "failed") return { text: "all failed", style: STATUS_STYLES.failed };
  if (tone === "partial") return { text: "some failed", style: "bg-[var(--warn-soft)] text-[var(--warn)]" };
  return { text: status, style: STATUS_STYLES[status] };
}
