import * as React from "react";
import { Link, useLocation, useNavigate, useSearchParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, apiErrorMessage } from "@/api/http";
import { createInstance, duplicateInstanceId, listInstances, type Instance } from "@/api/instances";
import { cancelJob, createJob, jobQueryOptions, type DocOutcome, type Job } from "@/api/jobs";
import { listConfigs, type ConfigDetail } from "@/api/configs";
import { runtimeQuery } from "@/api/runtime";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger } from "@/components/ui/select";
import { useConfirm } from "@/components/confirm-dialog";
import { ConfigStep } from "@/components/ingest-config-step";
import { RulesPanel } from "@/components/rules-panel";
import { RunWarnings } from "@/components/run-warnings";
import { GoneNotice, UploadStep } from "@/components/upload-step";
import { useAddSource } from "@/hooks/use-add-source";
import { usePageRef, usePageState } from "@/hooks/use-page-state";
import { toast } from "@/hooks/use-toast";
import { cn, plural } from "@/lib/utils";
import { defaultSinks, openingStep, runAgainStep } from "@/lib/ingest-wizard";
import { completedSummary, docLabel, failedJobWayOn, noDocumentsHint, outcomeCounts } from "@/lib/job-status";
import { hasFolderPath } from "@/lib/folder-change";
import { configStepReady, instanceNameFor, newInstanceRequest, rulesSaved } from "@/lib/ingest-config";
import type { SuggestedDraft } from "@/lib/suggest";
import { pageState } from "@/lib/page-state";
import {
  configTitle,
  SINK_OPTIONS,
  sinkLabel,
  SOURCE_TYPES,
  sourceLabel,
  sourcePathHint,
  sourcePathPlaceholder,
} from "@/lib/registry";

/** The query parameters a link opens the wizard with. */
const LINK_PARAMS = ["instance_id", "source_type", "source_path", "sinks"];

const STEPS = ["Type", "Destination", "Path & rules", "Review & run"] as const;
const NEW_INSTANCE = "__new__";

/** A picked choice's accent fill, on a button or a summary alike. */
const CHOSEN_STYLE = "border-[var(--accent)] bg-[var(--accent-soft)] font-semibold text-[var(--accent-ink)]";

const TERMINAL_STATUSES = new Set(["completed", "failed", "cancelled"]);

const OUTCOME_STYLES: Record<DocOutcome, string> = {
  updated: "bg-[var(--ok-soft)] text-[var(--ok)]",
  skipped: "bg-[var(--surface-2)] text-[var(--ink-muted)]",
  removed: "bg-[var(--surface-2)] text-[var(--ink-muted)]",
  failed: "bg-[var(--fail-soft)] text-[var(--fail)]",
};

interface Draft {
  name: string;
  sourceType: string;
  sourcePath: string;
  sinks: string[];
}

/** A step-1/2 pick, styled like the validated prototype's vB-opt cards
 * (prototype/loom-ui-flow, variant B "Guided Wizard"). */
function OptionCard({
  label,
  chosen,
  disabled,
  onClick,
}: {
  label: string;
  chosen: boolean;
  disabled?: boolean;
  onClick?: () => void;
}) {
  return (
    <button
      type="button"
      disabled={disabled}
      onClick={onClick}
      aria-pressed={chosen}
      className={cn(
        "rounded-lg border px-4 py-2.5 text-left text-sm transition-colors disabled:cursor-default",
        chosen
          ? CHOSEN_STYLE
          : "border-[var(--border)] text-[var(--ink)] enabled:hover:border-[var(--accent)]",
      )}
    >
      {label}
    </button>
  );
}

/** An instance's identity (ADR-0025): source type, path and the set of
 * sinks, as one comparable string. */
function instanceIdentity(draft: Draft): string {
  return JSON.stringify([draft.sourceType, draft.sourcePath.trim(), [...draft.sinks].sort()]);
}

export function Ingest() {
  const [searchParams] = useSearchParams();
  const location = useLocation();
  const queryClient = useQueryClient();
  const confirm = useConfirm();

  // A finished Add source is started afresh the next time it is opened, so a
  // second set of documents isn't added to the first (#213).
  const finishedOn = pageState.get<string>("ingest.finishedOn");
  if (finishedOn !== undefined && finishedOn !== location.key) pageState.claim("ingest", location.key);

  // The wizard and the job being watched are page state (#141, ADR-0045):
  // moving to another tab and back restores them. A link that opens the
  // wizard with parameters ("Run again") is a new start, so it drops what
  // the user left; going back to that same history entry doesn't.
  if (LINK_PARAMS.some((param) => searchParams.has(param))) pageState.claim("ingest", location.key);

  // "Run again" from an instance's detail page (ADR-0026) links here with
  // ?instance_id= — everything else about that instance (source/path/sinks,
  // its last config) comes from the same existing-instance pre-fill below,
  // not duplicated into its own set of query params.
  const prefilledInstanceId = searchParams.get("instance_id");
  const [wizardStep, setWizardStep] = usePageState("ingest.step", () => openingStep(prefilledInstanceId));
  // "Run again" (#77) until its instance has loaded or the user picks another.
  const openingRunAgain = usePageRef("ingest.openingRunAgain", prefilledInstanceId !== null);
  const [mode, setMode] = usePageState<"existing" | "new">("ingest.mode", prefilledInstanceId ? "existing" : "new");
  const isExisting = mode === "existing";
  const [selectedInstanceId, setSelectedInstanceId] = usePageState<string>("ingest.instanceId", prefilledInstanceId ?? "");
  const [draft, setDraft] = usePageState<Draft>("ingest.draft", () => ({
    name: "",
    sourceType: searchParams.get("source_type") ?? "",
    sourcePath: searchParams.get("source_path") ?? "",
    sinks: searchParams.get("sinks")?.split(",").filter(Boolean) ?? defaultSinks(SINK_OPTIONS),
  }));
  const [configId, setConfigId] = usePageState("ingest.configId", "");
  const [jobId, setJobId] = usePageState<string | null>("ingest.jobId", null);
  // The first run of the source being added, which ends Add source.
  const [addingJobId, setAddingJobId] = usePageState<string | null>("ingest.addingJobId", null);
  // A "new instance" run whose source and sinks already belong to an
  // instance (409, #75): that instance's id, and the identity it was for,
  // so the message disappears as soon as the user changes source, path or
  // sinks.
  const [duplicate, setDuplicate] = usePageState<{ instanceId: string; identity: string } | null>(
    "ingest.duplicate",
    null,
  );
  const identity = instanceIdentity(draft);

  const instancesQuery = useQuery({ queryKey: ["instances"], queryFn: listInstances });
  const configsQuery = useQuery({ queryKey: ["configs"], queryFn: listConfigs });
  const docker = useQuery(runtimeQuery).data?.docker ?? null;

  const selectedInstance: Instance | undefined = instancesQuery.data?.instances.find(
    (i) => i.id === selectedInstanceId,
  );

  function pickInstance(value: string) {
    openingRunAgain.current = false;
    setWizardStep(1);
    add.forget();
    // Another source's run is no longer the one that ends this visit.
    setAddingJobId(null);
    if (value === NEW_INSTANCE) {
      setMode("new");
      setSelectedInstanceId("");
    } else {
      setMode("existing");
      setSelectedInstanceId(value);
    }
  }

  // An existing instance's source/path/sinks (its identity, ADR-0025) are
  // locked once chosen; its config is deliberately left editable — ADR-0025
  // keeps config out of instance identity precisely so a re-run can use a
  // different one. `last_config_id` (the instance's most recent job's
  // config) just seeds the field with that value, same as source/path/sinks.
  // Seeding happens once per selection, not on every refetch of the
  // instances list: a run elsewhere changes that instance's last_* fields,
  // and re-seeding then would silently discard a config the user just picked.
  // Kept with the page state, so coming back doesn't seed again over a
  // config the user picked.
  const seededInstanceId = usePageRef<string | null>("ingest.seededInstanceId", null);
  React.useEffect(() => {
    if (!isExisting) {
      seededInstanceId.current = null;
      return;
    }
    if (!selectedInstance || seededInstanceId.current === selectedInstance.id) return;
    seededInstanceId.current = selectedInstance.id;
    setDraft((prev) => ({
      ...prev,
      sourceType: selectedInstance.source_type,
      sourcePath: selectedInstance.source_path,
      sinks: selectedInstance.sinks,
    }));
    setConfigId(selectedInstance.last_config_id ?? "");
  }, [isExisting, selectedInstance, seededInstanceId, setDraft, setConfigId]);

  const { data: instancesData, isFetching: instancesFetching } = instancesQuery;
  React.useEffect(() => {
    // A cached list can predate the instance, so "not found" waits for a fresh one.
    if (!openingRunAgain.current || !instancesData || (!selectedInstance && instancesFetching)) return;
    openingRunAgain.current = false;
    setWizardStep(runAgainStep(selectedInstance));
  }, [instancesData, instancesFetching, selectedInstance, openingRunAgain, setWizardStep]);

  const jobQuery = useQuery({ ...jobQueryOptions(jobId ?? ""), enabled: !!jobId });
  const job = jobQuery.data;
  // Coming back to a job, the cache holds its last poll from before the user
  // left: until a fresh one lands, a job that hadn't finished then may have
  // since (#141).
  const checkingJob = !!job && !TERMINAL_STATUSES.has(job.status) && !jobQuery.isFetchedAfterMount;
  const summary = job?.status === "completed" ? completedSummary(outcomeCounts(job.doc_statuses)) : null;

  // Toast once per job the moment polling observes it land in a terminal,
  // unsuccessful state — the inline banner below covers the same case for
  // anyone still looking at the page, this covers the "walked away" case
  // ADR-0016 has in mind for "job failed" feedback.
  // Kept with the page state, so coming back doesn't toast the same news again.
  const lastToastedStatus = usePageRef<Job["status"] | undefined>("ingest.lastToastedStatus", undefined);
  React.useEffect(() => {
    if (!job || job.status === lastToastedStatus.current) return;
    lastToastedStatus.current = job.status;
    if (job.status === "failed") {
      toast({ variant: "destructive", title: "Job failed", description: job.error ?? undefined });
    } else if (job.status === "cancelled") {
      toast({ title: "Job cancelled" });
    }
  }, [job, lastToastedStatus]);

  const add = useAddSource({
    draft,
    isExisting,
    selectedInstanceId,
    selectedInstance,
  });

  const runMutation = useMutation({
    mutationFn: async () => {
      const instanceId = add.uploading
        ? add.id!
        : isExisting
          ? selectedInstanceId
          : (await createInstance(newInstanceRequest(draft))).instance_id;
      return createJob({ instance_id: instanceId, config_id: configId });
    },
    onSuccess: (data) => {
      setJobId(data.job_id);
      if (!isExisting || add.unfinished) setAddingJobId(data.job_id);
      queryClient.invalidateQueries({ queryKey: ["instances"] });
      // It has run now, so it stays.
      for (const key of ["instance", "uploadState"]) queryClient.invalidateQueries({ queryKey: [key, add.id] });
    },
    onError: (error: unknown) => {
      // A source removed meanwhile: the server says what became of it.
      if (add.uploading && error instanceof ApiError && error.status === 404) {
        toast({ variant: "destructive", title: "Run failed", description: apiErrorMessage(error) });
        return;
      }
      const existingId = duplicateInstanceId(error);
      if (existingId) {
        // Shown inline on the Review step, with a way forward (#75).
        setDuplicate({ instanceId: existingId, identity });
        queryClient.invalidateQueries({ queryKey: ["instances"] });
        return;
      }
      // No path to speak of: such as a run started in another window.
      if (add.uploading && error instanceof ApiError && error.status === 409) {
        toast({ variant: "destructive", title: "Run failed", description: apiErrorMessage(error) });
        return;
      }
      const message =
        error instanceof ApiError && error.status === 409
          ? "A source with this path and sink(s) already exists."
          : "Failed to start the job.";
      toast({ variant: "destructive", title: "Run failed", description: message });
    },
  });

  const duplicateInstance =
    !isExisting && duplicate?.identity === identity
      ? (instancesQuery.data?.instances.find((i) => i.id === duplicate.instanceId) ?? { id: duplicate.instanceId, name: null })
      : null;

  /** Switch this run to the instance that already owns the source and
   * sinks, keeping the config the user picked rather than seeding that
   * instance's last one. */
  function switchToDuplicate(instanceId: string) {
    seededInstanceId.current = instanceId;
    setMode("existing");
    setSelectedInstanceId(instanceId);
  }

  // A run that found its folder empty, run again once the user confirms the
  // folder really is empty now (#139, ADR-0008).
  const emptyRunMutation = useMutation({
    mutationFn: (failed: Job) =>
      createJob({ instance_id: failed.instance_id, config_id: failed.config_id, allow_empty_source: true }),
    onSuccess: (data) => {
      setJobId(data.job_id);
      queryClient.invalidateQueries({ queryKey: ["instances"] });
    },
    onError: () => toast({ variant: "destructive", title: "Run failed", description: "Failed to start the job." }),
  });

  async function runEmpty(failed: Job) {
    const confirmed = await confirm({
      title: "Remove every document from this source?",
      description:
        "The folder was found empty, so the run will remove everything this source recorded from the graph. " +
        "Do this only if the folder really is empty now: in Docker, an empty folder can mean the host folder isn't mounted.",
      confirmLabel: "Remove and run",
    });
    if (confirmed) emptyRunMutation.mutate(failed);
  }

  const cancelMutation = useMutation({
    mutationFn: () => cancelJob(jobId!),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["job", jobId] }),
    onError: (error: unknown) => {
      const message =
        error instanceof ApiError && error.status === 409
          ? "That job already finished."
          : "Failed to cancel the job.";
      toast({ variant: "destructive", title: "Cancel failed", description: message });
    },
  });

  const availableConfigs = (configsQuery.data?.configs ?? []).filter((c) => c.source_type === draft.sourceType);
  const identityLocked = isExisting;

  // The Rules editor in a side panel over step 3 (#152): the config it's
  // editing, or null. Like any open dialog, not kept for a later visit
  // (ADR-0045); the wizard under it is.
  const [rulesPanelId, setRulesPanelId] = React.useState<string | null>(null);
  // Or a draft suggested from the folder (#153), not saved until the panel's Save.
  const [suggested, setSuggested] = React.useState<SuggestedDraft | null>(null);
  const closePanel = () => {
    setRulesPanelId(null);
    setSuggested(null);
  };
  const onRulesSaved = (detail: ConfigDetail) => {
    // Nothing else is left to choose for a source that never ran (#213).
    if (add.unfinished) setWizardStep(4);
    void rulesSaved({ queryClient, selectConfig: setConfigId, closePanel }, detail.id);
  };

  const stepValid = [
    draft.sourceType !== "",
    draft.sinks.length > 0,
    add.uploading
      ? add.fileCount > 0 && add.waiting === null && configId !== ""
      : draft.sourcePath.trim() !== "" && configId !== "",
    true,
  ];
  const canRun =
    stepValid[0] &&
    stepValid[1] &&
    stepValid[2] &&
    (!isExisting || selectedInstanceId !== "") &&
    (!add.uploading || add.id !== null) &&
    !runMutation.isPending &&
    // Running again would hit the same 409: use the existing instance or
    // change the path first (#75).
    !duplicateInstance;

  const navigate = useNavigate();
  // The run that ends Add source, still on the page, isn't a "Run again".
  const addingRun = addingJobId !== null && job?.id === addingJobId;
  const added = addingRun && job?.status === "completed";
  React.useEffect(() => {
    if (added) pageState.init("ingest.finishedOn", location.key);
  }, [added, location.key]);

  const handleCancel = async () => {
    const confirmed = await confirm({
      title: "Cancel this job?",
      description: "The job will stop at its next document boundary.",
      confirmLabel: "Cancel job",
    });
    if (confirmed) cancelMutation.mutate();
  };

  // Its folder is the server's, not the user's to see or change (#212).
  const uploadSource = add.uploading;
  // Where its rules are suggested and tried.
  const rulesPath = add.uploading ? (add.source?.source_path ?? "") : draft.sourcePath;
  const instanceChipLabel = isExisting ? selectedInstance?.name ?? "…" : (add.source?.name ?? "New source");
  const steps = add.uploading ? STEPS.map((s, i) => (i === 2 ? "Files & rules" : s)) : STEPS;
  const asPlace = !isExisting && draft.sourceType === "docx";

  return (
    <div className="pb-10">
      <h1 className="mb-4 text-lg font-semibold text-[var(--ink)]">{isExisting && !add.unfinished && !addingRun ? "Run again" : "Add source"}</h1>

      <div className="overflow-hidden rounded-xl border border-[var(--border)] bg-[var(--surface)]">
        <div className="grid min-h-[420px] md:grid-cols-[210px_1fr]">
          <div className="hidden border-r border-[var(--border)] py-5 md:block">
            {steps.map((label, i) => {
              const n = i + 1;
              const done = n < wizardStep;
              const current = n === wizardStep;
              return (
                <div
                  key={label}
                  className={cn(
                    "flex items-start gap-2.5 px-5 py-3 text-sm",
                    current ? "font-bold text-[var(--ink)]" : "text-[var(--ink-faint)]",
                  )}
                >
                  <div
                    className={cn(
                      "flex h-5 w-5 shrink-0 items-center justify-center rounded-full border-2 text-[11px]",
                      done && "border-[var(--ok)] bg-[var(--ok)] text-[var(--on-solid)]",
                      current && !done && "border-[var(--accent)] text-[var(--accent)]",
                      !done && !current && "border-[var(--border)]",
                    )}
                  >
                    {done ? "✓" : n}
                  </div>
                  {label}
                </div>
              );
            })}
          </div>

          <div className="min-w-0 p-4 sm:p-7">
            <Select value={isExisting ? selectedInstanceId : NEW_INSTANCE} onValueChange={pickInstance}>
              <SelectTrigger className="mb-4 h-auto w-fit gap-1.5 rounded-full border-0 bg-[var(--accent-soft)] px-3 py-1.5 text-xs font-semibold text-[var(--accent-ink)]">
                <span>Source: {instanceChipLabel}</span>
              </SelectTrigger>
              <SelectContent>
                <SelectItem value={NEW_INSTANCE}>+ New source</SelectItem>
                {instancesQuery.data?.instances.map((instance) => (
                  <SelectItem key={instance.id} value={instance.id}>
                    {instance.name}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>

            {wizardStep === 1 && (
              <div>
                <h2 className="mb-4 text-base font-semibold">Step 1 — Type</h2>
                <div className="flex flex-wrap gap-2.5">
                  {SOURCE_TYPES.map((s) => (
                    <OptionCard
                      key={s.value}
                      label={s.label}
                      chosen={draft.sourceType === s.value}
                      disabled={identityLocked}
                      onClick={() => setDraft((prev) => ({ ...prev, sourceType: s.value }))}
                    />
                  ))}
                </div>
              </div>
            )}

            {wizardStep === 2 && (
              <div>
                <h2 className="mb-4 text-base font-semibold">Step 2 — Destination</h2>
                {/* With one sink there's nothing to pick: say where the run goes (#77). */}
                {SINK_OPTIONS.length === 1 && draft.sinks.length === 1 ? (
                  <div>
                    <p className={cn("w-fit rounded-lg border px-4 py-2.5 text-sm", CHOSEN_STYLE)}>
                      <span aria-hidden="true">✓ </span>
                      {sinkLabel(draft.sinks)}
                      <span className="sr-only"> (selected)</span>
                    </p>
                    <p className="mt-2 text-xs text-[var(--ink-muted)]">
                      The only destination so far, so it&apos;s already selected.
                    </p>
                  </div>
                ) : (
                  <div className="flex flex-wrap gap-2.5">
                    {SINK_OPTIONS.map((sink) => (
                      <OptionCard
                        key={sink.value}
                        label={sink.label}
                        chosen={draft.sinks.includes(sink.value)}
                        disabled={identityLocked}
                        onClick={() =>
                          setDraft((prev) => ({
                            ...prev,
                            sinks: prev.sinks.includes(sink.value)
                              ? prev.sinks.filter((s) => s !== sink.value)
                              : [...prev.sinks, sink.value],
                          }))
                        }
                      />
                    ))}
                  </div>
                )}
              </div>
            )}

            {wizardStep === 3 && (
              <div className="max-w-2xl space-y-4">
                <h2 className="text-base font-semibold">{`Step 3 — ${steps[2]}`}</h2>
                {asPlace && (
                  <div className="flex flex-wrap gap-2.5" role="group" aria-label="Where the documents are">
                    <OptionCard label="Upload files" chosen={add.place === "upload"} onClick={() => add.setPlace("upload")} />
                    <OptionCard
                      label="Use a folder on the server"
                      chosen={add.place === "folder"}
                      onClick={() => add.setPlace("folder")}
                    />
                  </div>
                )}
                {!isExisting && add.newId && draft.sourceType !== "docx" && (
                  <p className="rounded-md bg-[var(--surface-2)] p-2.5 text-sm text-[var(--ink-muted)]">
                    The files you uploaded are kept in{" "}
                    <Link to={`/instances/${add.newId}`} className="underline">
                      their own source
                    </Link>
                    .
                  </p>
                )}
                {!isExisting && !add.uploading && (
                  <div className="max-w-md">
                    <Label htmlFor="instance-name">Name (optional)</Label>
                    <Input
                      id="instance-name"
                      value={draft.name}
                      onChange={(e) => setDraft((prev) => ({ ...prev, name: e.target.value }))}
                      placeholder="Auto-named from the path if left blank"
                    />
                  </div>
                )}
                {add.gone ? (
                  <GoneNotice
                    message={add.gone}
                    onStartOver={() => {
                      add.forget();
                      pickInstance(NEW_INSTANCE);
                    }}
                  />
                ) : add.unfinished ? (
                  <UploadStep
                    add={add}
                    name={draft.name}
                    onName={(name) => setDraft((prev) => ({ ...prev, name }))}
                    named={isExisting}
                  />
                ) : uploadSource ? (
                  <p className="max-w-md text-sm text-[var(--ink-muted)]">
                    This source reads the files uploaded to it.
                  </p>
                ) : (
                <div className="max-w-md">
                  <Label htmlFor="source-path">Path</Label>
                  <Input
                    id="source-path"
                    value={draft.sourcePath}
                    onChange={(e) => {
                      add.setPlace("folder");
                      setDraft((prev) => ({ ...prev, sourcePath: e.target.value }));
                    }}
                    disabled={identityLocked}
                    placeholder={sourcePathPlaceholder(draft.sourceType, docker)}
                    aria-describedby="source-path-hint"
                  />
                  <p id="source-path-hint" className="mt-1 text-xs text-[var(--ink-muted)]">
                    {sourcePathHint(draft.sourceType, docker)}
                  </p>
                </div>
                )}
                {/* Rules wait for the files they are read from. */}
                {(!add.uploading || (!add.gone && add.waiting === null && (add.fileCount > 0 || !add.unfinished))) && (
                <div>
                  {add.unfinished && add.fileCount > 0 && (
                    <p className="mb-2 text-sm text-[var(--ink)]">Next: choose how to read them.</p>
                  )}
                  <h3 className="mb-2 text-sm font-medium text-[var(--ink)]">Rules</h3>
                  <ConfigStep
                    sourceType={draft.sourceType}
                    sourcePath={rulesPath}
                    uploaded={add.uploading}
                    neverRan={add.unfinished}
                    ready={configStepReady({ ...draft, sourcePath: rulesPath })}
                    configs={configsQuery.data?.configs ?? []}
                    configsLoading={configsQuery.isPending}
                    instances={instancesQuery.data?.instances ?? []}
                    configId={configId}
                    onSelect={setConfigId}
                    onEditRules={setRulesPanelId}
                    onSuggested={setSuggested}
                    instanceName={
                      isExisting
                        ? (selectedInstance?.name ?? instanceNameFor(draft))
                        : (add.source?.name ?? instanceNameFor(draft))
                    }
                    chosenStyle={CHOSEN_STYLE}
                  />
                </div>
                )}
              </div>
            )}

            {wizardStep === 4 && (
              <div className="max-w-md">
                <h2 className="mb-4 text-base font-semibold">Step 4 — Review & run</h2>
                {[
                  ["Source", instanceChipLabel],
                  ["Type", sourceLabel(draft.sourceType)],
                  ["Destination", sinkLabel(draft.sinks)],
                  uploadSource
                    ? ["Files", add.fileCount > 0 ? plural(add.fileCount, "uploaded file") : "Uploaded files"]
                    : ["Path", draft.sourcePath.trim() || "—"],
                  ["Rules", configTitle(availableConfigs, configId)],
                ].map(([label, value]) => (
                  <div key={label} className="flex justify-between gap-4 border-b border-[var(--border)] py-2 text-sm">
                    <span className="text-[var(--ink-faint)]">{label}</span>
                    <span className="text-right font-mono text-[13px] break-all">{value}</span>
                  </div>
                ))}
                {duplicateInstance && (
                  <div
                    role="alert"
                    className="mt-4 rounded-md border border-[var(--fail)] bg-[var(--surface)] p-3 text-sm"
                  >
                    <p>
                      This path and destination already belong to{" "}
                      {duplicateInstance.name ? <strong>{duplicateInstance.name}</strong> : "an existing source"}.
                      Run that source instead, or change the path. If its folder was wrong, use{" "}
                      <strong>Change folder</strong> on it.
                    </p>
                    <div className="mt-2.5 flex gap-2.5">
                      <Button size="sm" onClick={() => switchToDuplicate(duplicateInstance.id)}>
                        Use it for this run
                      </Button>
                      {/* A real link (middle-click, new tab), styled like the outline button. */}
                      <Link
                        to={`/instances/${duplicateInstance.id}`}
                        className="inline-flex h-8 items-center rounded-md border border-[var(--control-border)] bg-[var(--surface)] px-3 text-xs font-medium hover:bg-[var(--hover)]"
                      >
                        Open it
                      </Link>
                      {hasFolderPath(draft.sourceType) && (
                        <Link
                          to={`/instances/${duplicateInstance.id}?change_folder=1`}
                          className="inline-flex h-8 items-center rounded-md border border-[var(--control-border)] bg-[var(--surface)] px-3 text-xs font-medium hover:bg-[var(--hover)]"
                        >
                          Change folder
                        </Link>
                      )}
                    </div>
                  </div>
                )}
              </div>
            )}

            <div className="mt-7 flex gap-2.5">
              {wizardStep > 1 && (
                <Button variant="outline" onClick={() => setWizardStep((s) => s - 1)}>
                  Back
                </Button>
              )}
              {wizardStep < 4 ? (
                <Button onClick={() => setWizardStep((s) => s + 1)} disabled={!stepValid[wizardStep - 1]}>
                  Next
                </Button>
              ) : added ? (
                <Button onClick={() => navigate("/ingest")}>Add another source</Button>
              ) : (
                <Button onClick={() => runMutation.mutate()} disabled={!canRun}>
                  {runMutation.isPending ? "Starting…" : "Run"}
                </Button>
              )}
            </div>
          </div>
        </div>
      </div>

      {(rulesPanelId || suggested) && (
        <RulesPanel
          key={suggested?.detail.id ?? rulesPanelId}
          configId={rulesPanelId ?? undefined}
          suggested={suggested ?? undefined}
          configs={configsQuery.data?.configs ?? []}
          onClose={closePanel}
          onSaved={onRulesSaved}
          saveLabel="Save and use"
        />
      )}

      {job && (
        <section className="mt-6 rounded-lg border border-[var(--border)] bg-[var(--surface)] p-4">
          <div className="flex items-center justify-between">
            {summary ? (
              <span className={cn("text-sm font-medium", summary.tone === "failed" && "text-[var(--fail)]", summary.tone === "empty" && "text-[var(--warn)]")}>
                Completed: {summary.counts}
                {summary.failed && (
                  <>
                    , <span className={cn(summary.tone === "partial" && "text-[var(--warn)]")}>{summary.failed}</span>
                  </>
                )}
              </span>
            ) : checkingJob ? (
              <span className="text-sm font-medium text-[var(--ink-muted)]">Checking status…</span>
            ) : (
              <span className="text-sm font-medium capitalize">{job.status}</span>
            )}
            {(job.status === "pending" || job.status === "running") && !checkingJob && (
              <Button variant="outline" size="sm" onClick={handleCancel}>
                Cancel job
              </Button>
            )}
          </div>

          <div className="mt-2 h-2 w-full overflow-hidden rounded-full bg-[var(--surface-2)]">
            <div
              className={cn("h-full transition-all", summary?.tone === "failed" ? "bg-[var(--fail)]" : "bg-[var(--accent)]")}
              style={{ width: `${Math.round(job.progress * 100)}%` }}
            />
          </div>

          {summary?.tone === "empty" && (
            <div role="alert" className="mt-3 rounded-md bg-[var(--warn-soft)] p-2 text-sm text-[var(--warn)]">
              <p>
                Nothing was added to the graph.{" "}
                {uploadSource ? "Upload files on the source's page." : noDocumentsHint(job.source_type)}
              </p>
              <Link to={`/rules/${encodeURIComponent(job.config_id)}`} className="mt-1.5 inline-block underline">
                Check the rules
              </Link>
            </div>
          )}

          <RunWarnings warnings={job.warnings} className="mt-3" />

          {job.status === "failed" && job.error && (
            <div role="alert" className="mt-3 rounded-md bg-[var(--fail-soft)] p-2 text-sm text-[var(--fail)]">
              <p>{job.error}</p>
              {failedJobWayOn(job) === "change_folder" && !uploadSource && (
                <Link to={`/instances/${job.instance_id}?tab=runs&change_folder=1`} className="mt-1.5 inline-block underline">
                  Change folder
                </Link>
              )}
              {failedJobWayOn(job) === "confirm_empty" && !uploadSource && (
                <Button
                  size="sm"
                  variant="outline"
                  className="mt-2"
                  disabled={emptyRunMutation.isPending}
                  onClick={() => void runEmpty(job)}
                >
                  The folder is empty: remove its documents
                </Button>
              )}
            </div>
          )}

          {job.doc_statuses.length > 0 && (
            <table className="mt-4 w-full text-left text-sm">
              <thead>
                <tr className="border-b border-[var(--border)] text-[var(--ink-faint)]">
                  <th className="py-1 font-medium">Document</th>
                  <th className="py-1 font-medium">Outcome</th>
                  <th className="py-1 font-medium">Warning</th>
                </tr>
              </thead>
              <tbody>
                {job.doc_statuses.map((doc) => (
                  <tr key={doc.doc_id} className="border-b border-[var(--border)] align-top">
                    <td className="py-1.5 pr-3 break-all">{docLabel(doc)}</td>
                    <td className="py-1.5">
                      <span className={cn("rounded px-1.5 py-0.5 text-xs font-medium", OUTCOME_STYLES[doc.outcome])}>
                        {doc.outcome}
                      </span>
                      {doc.outcome === "skipped" && (
                        <span className="ml-2 text-xs text-[var(--ink-muted)]">unchanged since last run</span>
                      )}
                    </td>
                    <td className="py-1.5">
                      {doc.warning && <span className="text-[var(--fail)]">{doc.warning}</span>}
                      {doc.error && (
                        <details>
                          <summary className="cursor-pointer text-[var(--fail)]">Error</summary>
                          <p className="mt-1 whitespace-pre-wrap text-[var(--ink-muted)]">{doc.error}</p>
                        </details>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}

          {job.status === "completed" && (
            <Link
              to={`/instances/${job.instance_id}`}
              className="mt-4 inline-block text-sm font-medium text-[var(--accent-ink)] underline"
            >
              View source
            </Link>
          )}

          {job.orphans.length > 0 && (
            <div className="mt-4">
              <h2 className="text-sm font-medium">Orphaned edges flagged</h2>
              <ul className="mt-1 space-y-1 text-sm text-[var(--ink-muted)]">
                {job.orphans.map((orphan) => (
                  <li key={orphan.edge_id}>
                    {orphan.edge_id} — {orphan.reason}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </section>
      )}
    </div>
  );
}
