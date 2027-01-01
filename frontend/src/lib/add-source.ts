/** Add source with uploaded files (#213): what it is called, when it goes if
 * it is never run, and what is waited for. */
import type { Instance } from "@/api/instances";
import type { Job } from "@/api/jobs";
import { summary, type UploadItem } from "@/lib/uploads";
import { plural } from "@/lib/utils";

/** Where a Word source's documents come from. */
export type Place = "upload" | "folder";

const DEFAULT_NAME = "Uploaded documents";

/** What was typed, or else a name no other source has: several people may be
 * adding one. */
export function uploadSourceName(typed: string, taken: string[]): string {
  if (typed.trim()) return typed.trim();
  const used = new Set(taken);
  if (!used.has(DEFAULT_NAME)) return DEFAULT_NAME;
  let n = 2;
  while (used.has(`${DEFAULT_NAME} (${n})`)) n++;
  return `${DEFAULT_NAME} (${n})`;
}

/** An upload source that was never run, so Add source carries on with it. */
export function isUnfinished(instance: Pick<Instance, "uploads" | "job_count"> | undefined): boolean {
  return !!instance?.uploads && instance.job_count === 0;
}

/** "31 January", with the year only when it isn't this one. */
export function plainDate(iso: string, now = new Date()): string {
  const date = new Date(iso);
  return date.toLocaleDateString("en-GB", {
    day: "numeric",
    month: "long",
    year: date.getFullYear() === now.getFullYear() ? undefined : "numeric",
  });
}

export function removalNote(removesAt: string, now = new Date()): string {
  return `If you don't run it, this source is removed on ${plainDate(removesAt, now)}.`;
}

/** What is still on its way, or null when nothing is. */
export function waitingFor(items: UploadItem[]): string | null {
  const { total, saved, failed, finished } = summary(items);
  if (finished) return null;
  return `Waiting for ${plural(total - saved - failed, "file")} of ${total}.`;
}

/** What to say after the latest run, if it left something unread in the
 * documents it read. Rules without layouts report nothing, so silence here
 * says nothing either. */
export function justReadNotice(job: Pick<Job, "status" | "doc_statuses"> | undefined): string | null {
  if (!job || job.status !== "completed") return null;
  const read = job.doc_statuses.filter((d) => d.outcome === "updated");
  const missed = read.filter((d) => d.unread).length;
  if (missed === 0) return null;
  if (read.length === 1) return "The document just read has IDs these rules didn't read.";
  return `${missed} of the ${read.length} documents just read ${missed === 1 ? "has" : "have"} IDs these rules didn't read.`;
}
