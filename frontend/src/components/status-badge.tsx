import type { JobStatus } from "@/api/jobs";
import { jobBadge, type OutcomeCounts } from "@/lib/job-status";
import { cn } from "@/lib/utils";

/** A job status pill, shared by the Instances list (last run's status) and
 * an instance's job-history table. Given the job's outcomes, a completed
 * job also shows whether any failed. */
export function StatusBadge({ status, outcomes }: { status: JobStatus; outcomes?: OutcomeCounts | null }) {
  const { text, style } = jobBadge(status, outcomes);
  return <span className={cn("whitespace-nowrap rounded-full px-2 py-0.5 text-[11px] font-semibold", style)}>{text}</span>;
}
