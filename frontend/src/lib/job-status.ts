import type { Instance } from "@/api/instances";
import type { DocStatus, Job, JobStatus } from "@/api/jobs";

/** Shared pill styling for a job's status, used by the Instances list
 * (its last run's status) and an instance's job-history table. */
export const STATUS_STYLES: Record<JobStatus, string> = {
  completed: "bg-[var(--ok-soft)] text-[var(--ok)]",
  failed: "bg-[var(--fail-soft)] text-[var(--fail)]",
  cancelled: "bg-[var(--surface-2)] text-[var(--ink-muted)]",
  running: "bg-[var(--accent-soft)] text-[var(--accent-ink)]",
  pending: "bg-[var(--surface-2)] text-[var(--ink-muted)]",
};

/** A document by path or work item, for job results and the Graph page's edge
 * panel. Older results have no label, and a work item with no title ends in the
 * separator. */
export function docLabel(doc: Pick<DocStatus, "doc_id" | "label">): string {
  return doc.label?.replace(/: $/, "") || doc.doc_id;
}

/** How many documents a job left with each outcome, as the Instances API
 * reports for an instance's last job. */
export type OutcomeCounts = NonNullable<Instance["last_job_outcomes"]>;

export function outcomeCounts(docs: DocStatus[]): OutcomeCounts {
  const counts: OutcomeCounts = { updated: 0, skipped: 0, removed: 0, failed: 0 };
  for (const doc of docs) counts[doc.outcome] += 1;
  return counts;
}

export interface CompletedSummary {
  /** "failed": every document failed; "partial": only some did; "empty": the
   * run found no documents at all, as when the rules don't cover the folder. */
  tone: "ok" | "partial" | "failed" | "empty";
  /** The outcomes that aren't failures, as "1 updated, 2 skipped". */
  counts: string;
  /** "3 failed", or null when nothing did. Separate so it can be styled. */
  failed: string | null;
}

/** What a completed job did. Its status says "completed" even when every
 * document failed, so the header has to be read from the outcomes. */
export function completedSummary({ updated, skipped, removed, failed }: OutcomeCounts): CompletedSummary {
  const total = updated + skipped + removed + failed;
  // An unchanged document counts as skipped, so zero means none were found.
  if (total === 0) return { tone: "empty", counts: "no documents found", failed: null };
  // "updated" shows even at zero: "0 updated" is the news when all failed.
  const counts = [`${updated} updated`];
  if (skipped > 0) counts.push(`${skipped} skipped`);
  if (removed > 0) counts.push(`${removed} removed`);
  return {
    tone: failed === 0 ? "ok" : failed === total ? "failed" : "partial",
    counts: counts.join(", "),
    failed: failed === 0 ? null : `${failed} failed`,
  };
}

/** A job's badge. A completed job with failures says so in words, not by
 * colour alone, by the same tones as the completed-job header. Without the
 * outcomes it shows the plain status. */
export function jobBadge(status: JobStatus, outcomes: OutcomeCounts | null = null): { text: string; style: string } {
  const tone = status === "completed" && outcomes ? completedSummary(outcomes).tone : "ok";
  if (tone === "failed") return { text: "all failed", style: STATUS_STYLES.failed };
  if (tone === "partial") return { text: "some failed", style: "bg-[var(--warn-soft)] text-[var(--warn)]" };
  if (tone === "empty") return { text: "no documents", style: "bg-[var(--warn-soft)] text-[var(--warn)]" };
  return { text: status, style: STATUS_STYLES[status] };
}

/** What a failed job's page offers next (#139): Change folder when the folder
 * wasn't found, or a confirmed run when it was found empty. */
export function failedJobWayOn(job: Pick<Job, "status" | "error_code">): "change_folder" | "confirm_empty" | null {
  if (job.status !== "failed") return null;
  if (job.error_code === "source_not_found") return "change_folder";
  if (job.error_code === "empty_source") return "confirm_empty";
  return null;
}

/** What to check when a completed run found no documents. A first run like
 * that isn't an error to the server, but it's rarely what the user wanted. */
export function noDocumentsHint(sourceType: string): string {
  switch (sourceType) {
    case "obsidian":
      return "Knotlore reads only the folders named in the rules. Check that they match the top-level folders in your vault, including capitals, and that the path is the vault itself, not the folder above it.";
    case "docx":
      return "Check that the path is the folder that holds your .docx files.";
    default:
      return "Check the source's path and its rules.";
  }
}
