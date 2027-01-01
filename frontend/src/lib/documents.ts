/** What a source's page shows about its documents (#211). */
import type { JobStatus } from "@/api/jobs";

/** Word and Obsidian sources hold files. An Azure DevOps or Git source holds
 * thousands of items that aren't, so its page lists only its runs. */
export function hasDocumentsTab(sourceType: string): boolean {
  return sourceType === "docx" || sourceType === "obsidian";
}

/** A label as its folder, with the last slash, and its file name. A row from
 * before labels were recorded has only its id to go by. */
export function documentName(label: string | null, docId: string): { folder: string; name: string } {
  if (!label) return { folder: "", name: `Name not recorded (${docId.slice(0, 8)})` };
  const cut = label.lastIndexOf("/") + 1;
  return { folder: label.slice(0, cut), name: label.slice(cut) };
}

export const DOCUMENT_STATES = {
  read: { text: "Read", style: "bg-[var(--ok-soft)] text-[var(--ok)]" },
  warning: { text: "Warning", style: "bg-[var(--warn-soft)] text-[var(--warn)]" },
  failed: { text: "Failed", style: "bg-[var(--fail-soft)] text-[var(--fail)]" },
  waiting: { text: "Waiting", style: "bg-[var(--surface-2)] text-[var(--ink-muted)]" },
} as const;

/** What to say above the list about the latest run, which the states below may
 * not show: a run that failed as a whole leaves them as they were. */
export function latestRunNotice(status: JobStatus | null, error: string | null): string | null {
  if (status === "pending" || status === "running") return "A run is in progress. The list updates when it finishes.";
  if (status === "cancelled") return "The last run was cancelled before it finished.";
  if (status === "failed") return error ? `The last run failed: ${error}` : "The last run failed.";
  return null;
}

/** How many requirements a document has, as the list says it. One that was
 * never read has no number: a 0 would read as read, and empty. */
export function requirementCount(requirements: number | undefined, lastReadAt: string | null): string {
  if (requirements === undefined || (requirements === 0 && !lastReadAt)) return "—";
  return String(requirements);
}
