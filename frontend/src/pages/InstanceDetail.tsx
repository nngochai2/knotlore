import * as React from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, apiErrorMessage } from "@/api/http";
import { deleteInstance, getInstance, renameInstance } from "@/api/instances";
import { listJobs, type Job } from "@/api/jobs";
import { listConfigs } from "@/api/configs";
import { configTitle, sinkLabel, sourceLabel, sourcePlace } from "@/lib/registry";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { ChangeFolderDialog } from "@/components/change-folder-dialog";
import { useConfirm } from "@/components/confirm-dialog";
import { RunWarnings } from "@/components/run-warnings";
import { SourceDocuments } from "@/components/source-documents";
import { REVIEW_BUTTON, SourceReview } from "@/components/source-review";
import { StatusBadge } from "@/components/status-badge";
import { noDocumentsHint, outcomeCounts } from "@/lib/job-status";
import { toast } from "@/hooks/use-toast";
import { hasFolderPath } from "@/lib/folder-change";
import { hasDocumentsTab } from "@/lib/documents";
import { isUnfinished } from "@/lib/add-source";
import { cn } from "@/lib/utils";
import { useRestoredScroll } from "@/hooks/use-page-state";

const JOB_HISTORY_LIMIT = 50;

function jobDetail(job: Job, uploads: boolean): string {
  if (job.status === "failed") return job.error ?? "Failed";
  if (job.status === "pending" || job.status === "running") return "In progress";
  if (job.status === "cancelled") return "Cancelled";
  const counts = new Map<string, number>();
  for (const doc of job.doc_statuses) counts.set(doc.outcome, (counts.get(doc.outcome) ?? 0) + 1);
  if (counts.size === 0 && uploads) return "No documents: the source has no uploaded files.";
  if (counts.size === 0) return `No documents found. ${noDocumentsHint(job.source_type)}`;
  return [...counts.entries()].map(([outcome, n]) => `${n} ${outcome}`).join(", ");
}

export function InstanceDetail() {
  const { id } = useParams<{ id: string }>();
  const instanceId = id!;
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const confirm = useConfirm();

  const [renameOpen, setRenameOpen] = React.useState(false);
  const [renameValue, setRenameValue] = React.useState("");
  const [searchParams, setSearchParams] = useSearchParams();
  // A failed run's "Change folder" links here with ?change_folder=1 (#139).
  const [folderOpen, setFolderOpen] = React.useState(() => searchParams.get("change_folder") === "1");

  const instanceQuery = useQuery({
    queryKey: ["instance", instanceId],
    queryFn: () => getInstance(instanceId),
    // A 404 won't fix itself — show "doesn't exist" now instead of after retries.
    retry: (failureCount, error) => !(error instanceof ApiError && error.status === 404) && failureCount < 3,
    // How the page hears of runs, this one's or someone else's. The job list
    // holds every document's status, too much to ask for again and again.
    refetchInterval: (query) => {
      const status = query.state.data?.last_status;
      return status === "pending" || status === "running" ? 3000 : 15000;
    },
  });
  const listsDocuments = instanceQuery.data !== undefined && hasDocumentsTab(instanceQuery.data.source_type);
  const tab = listsDocuments && searchParams.get("tab") !== "runs" ? "documents" : "runs";
  // Changes when a run starts or finishes, so what a run changes is read again.
  const runs = `${instanceQuery.data?.job_count}:${instanceQuery.data?.last_status}`;
  const jobsQuery = useQuery({
    queryKey: ["jobs", "forInstance", instanceId, runs],
    queryFn: () => listJobs({ instanceId, limit: JOB_HISTORY_LIMIT }),
    enabled: instanceQuery.data !== undefined && tab === "runs",
    placeholderData: keepPreviousData,
  });
  const configsQuery = useQuery({ queryKey: ["configs"], queryFn: listConfigs });

  const instance = instanceQuery.data;
  // Each Instance keeps its own scroll position (#141); its dialogs are modal,
  // so the user closes them before leaving. Hooks above the early returns.
  useRestoredScroll(`instance:${instanceId}`, instance !== undefined && (tab === "documents" || !jobsQuery.isPending));

  const renameMutation = useMutation({
    mutationFn: (name: string) => renameInstance(instanceId, name),
    onSuccess: () => {
      setRenameOpen(false);
      queryClient.invalidateQueries({ queryKey: ["instance", instanceId] });
      queryClient.invalidateQueries({ queryKey: ["instances"] });
      toast({ title: "Source renamed" });
    },
    onError: () => toast({ variant: "destructive", title: "Rename failed" }),
  });

  const deleteMutation = useMutation({
    mutationFn: () => deleteInstance(instanceId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["instances"] });
      toast({ title: "Source deleted" });
      navigate("/instances");
    },
    onError: () => toast({ variant: "destructive", title: "Delete failed" }),
  });

  const handleDelete = async () => {
    const confirmed = await confirm({
      title: "Delete this source?",
      description: instance?.uploads
        ? "This removes the source and its job history. Its requirements stay in the graph. Its uploaded files are kept on the server for 30 days, but can't be restored from this page."
        : "This removes the source and its job history only — graph/vector data already written by its runs is left exactly as-is.",
      confirmLabel: "Delete source",
    });
    if (confirmed) deleteMutation.mutate();
  };

  // Replaced, not pushed: Back then leaves the page, where unsaved edits ask
  // first, rather than closing the review on the same one (#215).
  const setReview = (open: boolean) =>
    setSearchParams(
      (params) => {
        if (open) params.set("review", "1");
        else params.delete("review");
        return params;
      },
      { replace: true },
    );

  const submitRename = () => {
    const name = renameValue.trim();
    if (name !== "" && !renameMutation.isPending) renameMutation.mutate(name);
  };

  if (instanceQuery.isPending) return <p className="text-sm text-[var(--ink-faint)]">Loading source…</p>;
  if (!instance) {
    const notFound = instanceQuery.error instanceof ApiError && instanceQuery.error.status === 404;
    return (
      <div className="pb-10">
        <Link to="/instances" className="mb-3.5 inline-block text-[12.5px] text-[var(--accent)]">
          ← All sources
        </Link>
        <p className="text-sm text-[var(--ink-muted)]">
          {notFound
            ? // The server says what became of one with uploaded files (#213).
              apiErrorMessage(instanceQuery.error) === "Source not found"
              ? "This source doesn't exist — it may have been deleted."
              : apiErrorMessage(instanceQuery.error)
            : "Couldn't load this source."}
        </p>
        {!notFound && (
          <Button variant="outline" className="mt-3" onClick={() => instanceQuery.refetch()}>
            Retry
          </Button>
        )}
      </div>
    );
  }

  return (
    <div className="pb-10">
      <Link to="/instances" className="mb-3.5 inline-block text-[12.5px] text-[var(--accent)]">
        ← All sources
      </Link>

      <div className="mb-4 flex flex-wrap items-start justify-between gap-3 [overflow-wrap:anywhere]">
        <div>
          <h1 className="mb-1 text-lg font-semibold text-[var(--ink)]">{instance.name}</h1>
          <div className="text-xs text-[var(--ink-muted)]">
            {sourceLabel(instance.source_type)}
            {instance.uploads ? " · " : " "}
            <span className={cn(!instance.uploads && "font-mono")}>{sourcePlace(instance).path}</span>
            {sourcePlace(instance).sample && " (sample data)"} ·{" "}
            {sinkLabel(instance.sinks)} ·{" "}
            <span className="font-mono">{configTitle(configsQuery.data?.configs ?? [], instance.last_config_id)}</span>
          </div>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button variant="outline" onClick={() => navigate(`/ingest?instance_id=${instance.id}`)}>
            {isUnfinished(instance) ? "Finish adding" : "Run again"}
          </Button>
          <Button
            variant="outline"
            onClick={() => {
              setRenameValue(instance.name);
              setRenameOpen(true);
            }}
          >
            Rename
          </Button>
          {/* There are no rules to review before the first run. */}
          {instance.source_type === "docx" && !isUnfinished(instance) && (
            <Button id={REVIEW_BUTTON} variant="outline" onClick={() => setReview(true)}>
              Review rules
            </Button>
          )}
          {hasFolderPath(instance.source_type) && !instance.uploads && (
            <Button variant="outline" onClick={() => setFolderOpen(true)}>
              Change folder
            </Button>
          )}
          <Button
            variant="outline"
            className="border-[var(--fail)] text-[var(--fail)] hover:bg-[var(--fail-soft)]"
            onClick={handleDelete}
          >
            Delete
          </Button>
        </div>
      </div>

      {listsDocuments && (
        <nav aria-label="Source views" className="mt-5 flex gap-5 border-b border-[var(--border)] text-sm">
          {(["documents", "runs"] as const).map((name) => (
            <Link
              key={name}
              to={name === "runs" ? "?tab=runs" : "?"}
              replace
              aria-current={tab === name ? "page" : undefined}
              className={cn(
                "-mb-px border-b-2 py-2 font-medium",
                tab === name
                  ? "border-[var(--accent)] text-[var(--ink)]"
                  : "border-transparent text-[var(--ink-muted)]",
              )}
            >
              {name === "documents" ? "Documents" : `Runs (${instance.job_count})`}
            </Link>
          ))}
        </nav>
      )}

      {tab === "documents" ? (
        <SourceDocuments key={instance.id} instance={instance} runs={runs} />
      ) : (
      <div className="mt-6 overflow-x-auto">
        {!listsDocuments && (
          <h2 className="mb-2.5 text-xs font-semibold uppercase tracking-wide text-[var(--ink-faint)]">
            Job history ({instance.job_count})
          </h2>
        )}
        <table className="w-full text-left text-sm">
          <thead>
            <tr className="border-b border-[var(--border)] text-[var(--ink-faint)]">
              <th className="py-1 font-medium">Job</th>
              <th className="py-1 font-medium">Started</th>
              <th className="py-1 font-medium">Status</th>
              <th className="py-1 font-medium">Detail</th>
            </tr>
          </thead>
          <tbody>
            {jobsQuery.data?.jobs.map((job) => (
              <tr key={job.id} className="border-b border-[var(--border)] align-top">
                <td className="py-1.5 font-mono text-xs">{job.id.slice(0, 8)}</td>
                <td className="py-1.5">{new Date(job.created_at).toLocaleString()}</td>
                <td className="py-1.5">
                  <StatusBadge status={job.status} outcomes={outcomeCounts(job.doc_statuses)} />
                </td>
                <td className="py-1.5 text-[var(--ink-muted)]">
                  {jobDetail(job, instance.uploads)}
                  <RunWarnings warnings={job.warnings} className="mt-1" />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {jobsQuery.isError && (
          <p className="mt-3 text-sm text-[var(--fail)]">Couldn't load this source's job history.</p>
        )}
        {jobsQuery.data?.jobs.length === 0 && (
          <p className="mt-3 text-sm text-[var(--ink-faint)]">No runs yet.</p>
        )}
        {jobsQuery.data && jobsQuery.data.total > jobsQuery.data.jobs.length && (
          <p className="mt-3 text-xs text-[var(--ink-faint)]">
            Showing the {JOB_HISTORY_LIMIT} most recent of {jobsQuery.data.total} runs.
          </p>
        )}
      </div>
      )}

      {searchParams.get("review") === "1" && instance.source_type === "docx" && (
        <SourceReview
          key={instance.id}
          instance={instance}
          onClose={() => setReview(false)}
          onChangeFolder={() => {
            setReview(false);
            setFolderOpen(true);
          }}
        />
      )}

      {folderOpen && hasFolderPath(instance.source_type) && !instance.uploads && (
        <ChangeFolderDialog
          instance={instance}
          onClose={() => {
            setFolderOpen(false);
            if (searchParams.has("change_folder")) {
              setSearchParams(
                (params) => {
                  params.delete("change_folder");
                  return params;
                },
                { replace: true },
              );
            }
          }}
        />
      )}

      <Dialog open={renameOpen} onOpenChange={setRenameOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Rename source</DialogTitle>
          </DialogHeader>
          <form
            id="rename-instance"
            onSubmit={(e) => {
              e.preventDefault();
              submitRename();
            }}
          >
            <Input autoFocus value={renameValue} onChange={(e) => setRenameValue(e.target.value)} />
          </form>
          <DialogFooter>
            <Button variant="outline" onClick={() => setRenameOpen(false)}>
              Cancel
            </Button>
            <Button
              type="submit"
              form="rename-instance"
              disabled={renameValue.trim() === "" || renameMutation.isPending}
            >
              Save
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
