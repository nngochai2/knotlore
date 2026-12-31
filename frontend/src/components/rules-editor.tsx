/** The Rules editor (#11; spec §9; ADR-0024, ADR-0042): edit a rule config
 * through forms generated from its JSON Schema, preview what it extracts
 * from a sample, and save. The Rules page shows it full height; the Ingest
 * wizard opens it in a side panel over step 3 (#152).
 *
 * Layout (ADR-0042 as amended): a toolbar (config, sample, Preview, Save)
 * over the rules on the left and the preview graph. The rules are guided
 * questions for a new config (#155), else a readable summary whose chips
 * open an editor in a slide-over over the graph; clicking a graph element
 * opens an inspect panel; "View as table" opens a drawer over the graph's
 * bottom.
 *
 * Edits stay in component state until Save writes the whole config. Preview
 * sends the unsaved edits, so the graph shows what the form says, not
 * what's on disk.
 *
 * Each config's question, sample, preview, open editor and table drawer are page state
 * (#141, ADR-0045), shared by the page and the panel. Unsaved edits aren't
 * kept: leaving with them asks first, and leaving discards them.
 *
 * A config not saved yet (`isNew`: a suggested draft, #153) previews against
 * the user's folder instead of a sample, straight away, and Save creates it
 * with `POST /configs`. Until then it counts as unsaved. */
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { useBlocker } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Trash2, X } from "lucide-react";

import {
  configErrorMessage,
  createConfig,
  getCredentialStatus,
  listSamples,
  previewConfig,
  previewNewConfig,
  updateConfig,
  type ConfigData,
  type ConfigDetail,
  type Sample,
} from "@/api/configs";
import { useConfirm } from "@/components/confirm-dialog";
import { EdgeNamesToggle } from "@/components/graph-panels";
import { PreviewGraphCanvas, type GraphSelection } from "@/components/preview-graph-canvas";
import { InspectPanel, TableDrawer } from "@/components/preview-panels";
import { UnreadPanel } from "@/components/unread-panel";
import { GuidedQuestions } from "@/components/guided-questions";
import { RulesSummary } from "@/components/rules-summary";
import { SettingEditor } from "@/components/setting-editor";
import { Button } from "@/components/ui/button";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { usePageState } from "@/hooks/use-page-state";
import { toast } from "@/hooks/use-toast";
import { configErrors } from "@/lib/form-schema";
import { toPreviewGraph, type PreviewResult } from "@/lib/preview-graph";
import {
  addRule,
  deleteRule,
  essentialSettings,
  initialStep,
  ruleEntries,
  sameConfig,
  settingEntry,
  settingKeysWithErrors,
  settingsOf,
  type FormEntry,
  type JsonSchema,
  type RuleList,
  type Step,
} from "@/lib/config-settings";
import { sampleFileExtension, sourceLabel } from "@/lib/registry";
import { editorScope, leavingLosesEdits, stepKey, viewKey } from "@/lib/rules-page";
import { cn, plural } from "@/lib/utils";

const UPLOAD = "__upload__";

export type RulesEditorProps = {
  saved: ConfigDetail;
  configs: { id: string; title: string }[];
  /** Switches to another config from the toolbar's picker. Without it the
   * toolbar names this config instead, as in the Ingest panel. */
  onSwitchConfig?: (id: string) => void;
  /** Called with the saved config after Save. */
  onSaved?: (detail: ConfigDetail) => void;
  /** Told whether there are unsaved edits, for a panel's close guard. */
  onDirtyChange?: (dirty: boolean) => void;
  /** `saved` isn't saved yet (a suggested draft): Save creates it. */
  isNew?: boolean;
  /** The user's folder, which a new config previews against. */
  folder?: string;
  /** Extra toolbar actions, before the save status. */
  toolbarEnd?: ReactNode;
  /** For a new config: what it opens on instead of the rules and graph,
   * which "Edit rules" goes to. It is previewed again after each change. */
  review?: (state: ReviewState) => ReactNode;
  /** The Save button's words. */
  saveLabel?: string;
  /** Shown beside the graph, with the draft and a way to change it. */
  beside?: (draft: ConfigData, setDraft: (data: ConfigData) => void) => ReactNode;
  className?: string;
};

export type ReviewState = {
  draft: ConfigData;
  setDraft: (data: ConfigData) => void;
  preview: PreviewResult | null;
  /** Whether `preview` is of `draft`. */
  current: boolean;
  error: string | null;
  retry: () => void;
};

export function RulesEditor({
  saved,
  configs,
  onSwitchConfig,
  onSaved,
  onDirtyChange,
  isNew = false,
  folder,
  beside,
  toolbarEnd,
  className,
  review,
  saveLabel = "Save",
}: RulesEditorProps) {
  const confirm = useConfirm();
  const queryClient = useQueryClient();
  const schema = saved.json_schema as JsonSchema;

  const [draft, setDraft] = useState<ConfigData>(saved.data);
  // Page state, per config (#141). The draft above isn't: see the header.
  const scope = editorScope(saved.id, isNew);
  const [step, setStep] = usePageState<Step>(stepKey(scope), initialStep(isNew));
  const [openKey, setOpenKey] = usePageState<string | null>(`${scope}.openKey`, null);
  const [sample, setSample] = usePageState<Sample | null>(`${scope}.sample`, null);
  const [selection, setSelection] = useState<GraphSelection>(null);
  const [drawerOpen, setDrawerOpen] = usePageState(`${scope}.drawerOpen`, false);
  const [showNames, setShowNames] = usePageState("rules.showNames", true);
  const [view, setView] = usePageState<"review" | "rules">(viewKey(scope), "review");
  const reviewing = review !== undefined && view === "review";
  // A preview with the config data it was made from. Coming back, it shows
  // only if that is the saved config: a preview of edits that were discarded
  // on leaving, or of a config changed since, would show what isn't there.
  const [previewed, setPreviewed] = usePageState<{ result: PreviewResult; data: ConfigData } | null>(
    `${scope}.preview`,
    null,
    { keep: (stored) => stored === null || sameConfig(stored.data, saved.data) },
  );
  const preview = previewed?.result ?? null;
  const fileInput = useRef<HTMLInputElement>(null);
  // A new config's document in the folder: the one picked, or the first.
  const [folderDocument, setFolderDocument] = useState<string | null>(null);

  const dirty = isNew || !sameConfig(draft, saved.data);
  useEffect(() => onDirtyChange?.(dirty), [dirty, onDirtyChange]);
  const settings = useMemo(() => settingsOf(schema), [schema]);
  const questions = useMemo(() => essentialSettings(schema), [schema]);
  // A number past the questions (a schema with fewer) shows the summary.
  const asking = typeof step === "number" && step < questions.length ? step : null;
  const errors = useMemo(() => configErrors(schema, draft), [schema, draft]);
  const errorKeys = useMemo(() => settingKeysWithErrors(schema, draft, errors), [schema, draft, errors]);
  const openSetting = settings.find((s) => s.key === openKey);
  const openEntry: FormEntry | null =
    asking !== null
      ? null
      : openSetting
        ? settingEntry(openSetting, draft)
        : (ruleEntries(draft, schema).find((e) => e.key === openKey) ?? null);
  const graph = useMemo(() => (preview ? toPreviewGraph(preview) : null), [preview]);

  // Leaving with unsaved edits asks first: closing or reloading the tab
  // (the browser's own prompt), and any in-app navigation away from this
  // config (top nav, config picker, back/forward).
  useEffect(() => {
    if (!dirty) return;
    const warn = (event: BeforeUnloadEvent) => event.preventDefault();
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);
  const blocker = useBlocker(({ currentLocation, nextLocation }) =>
    leavingLosesEdits(dirty, currentLocation.pathname, nextLocation.pathname),
  );
  useEffect(() => {
    if (blocker.state !== "blocked") return;
    void confirm({
      title: "Discard unsaved changes?",
      description: `Your edits to ${saved.title} haven't been saved.`,
      confirmLabel: "Discard",
    }).then((leave) => (leave ? blocker.proceed() : blocker.reset()));
  }, [blocker, confirm, saved.title]);

  const samplesQuery = useQuery({
    queryKey: ["configs", saved.id, "samples"],
    queryFn: () => listSamples(saved.id),
    enabled: !isNew,
  });
  const samples = samplesQuery.data;
  // Default to the first fixture, so Preview works straight away; the same
  // when a kept fixture is no longer in the list.
  const sampleGone =
    sample !== null && "fixtureId" in sample && samples !== undefined && !samples.fixtures.includes(sample.fixtureId);
  useEffect(() => {
    if (!isNew && (sample === null || sampleGone) && samples?.fixtures[0]) setSample({ fixtureId: samples.fixtures[0] });
  }, [isNew, sample, sampleGone, samples, setSample]);

  // Only an Azure DevOps config names variables; re-checked after each save.
  const credentialsQuery = useQuery({
    queryKey: ["configs", saved.id, "credentials"],
    queryFn: () => getCredentialStatus(saved.id),
    enabled: !isNew && saved.source_type === "azure_devops",
  });

  const previewMutation = useMutation({
    mutationFn: (data: ConfigData) => previewConfig(saved.id, sample!, data),
    onSuccess: (result, data) => {
      setPreviewed({ result, data });
      setSelection(null);
    },
    onError: (error) => toast({ variant: "destructive", title: "Preview failed", description: configErrorMessage(error) }),
  });

  // A new config previews against the folder, as soon as it opens and then
  // on each Preview: a query of what was asked for last.
  const [folderRequest, setFolderRequest] = useState<{ data: ConfigData; document: string | null } | null>(
    isNew && folder ? { data: saved.data, document: null } : null,
  );
  const folderPreview = useQuery({
    queryKey: ["configs", "new", saved.id, "preview", folder, folderRequest],
    queryFn: () => previewNewConfig(saved.source_type, folderRequest!.data, folder ?? "", folderRequest!.document),
    enabled: folderRequest !== null,
    retry: false,
    staleTime: Infinity,
  });
  const folderResult = folderPreview.data;
  useEffect(() => {
    if (folderResult === undefined || folderRequest === null) return;
    setPreviewed({ result: folderResult, data: folderRequest.data });
    setSelection(null);
  }, [folderResult, folderRequest, setPreviewed]);
  const folderError = folderPreview.error;
  useEffect(() => {
    if (folderError) toast({ variant: "destructive", title: "Preview failed", description: configErrorMessage(folderError) });
  }, [folderError]);

  const previewing = isNew ? folderPreview.isFetching : previewMutation.isPending;
  // The review previews each change by itself, one preview at a time: what
  // changed meanwhile goes into the next one, so a late answer is never shown.
  const stale = folderRequest !== null && !sameConfig(folderRequest.data, draft);
  const previewable = errors.length === 0;
  useEffect(() => {
    if (reviewing && stale && previewable && !folderPreview.isFetching) {
      setFolderRequest({ data: draft, document: folderDocument });
    }
  }, [reviewing, stale, previewable, folderPreview.isFetching, draft, folderDocument]);
  const runPreview = (data: ConfigData, document = folderDocument) =>
    isNew ? setFolderRequest({ data, document }) : previewMutation.mutate(data);

  const saveMutation = useMutation({
    mutationFn: () =>
      isNew ? createConfig({ id: saved.id, source_type: saved.source_type, data: draft }) : updateConfig(saved.id, draft),
    onSuccess: (detail) => {
      queryClient.setQueryData(["configs", saved.id], detail);
      queryClient.invalidateQueries({ queryKey: ["configs", saved.id, "credentials"] });
      queryClient.invalidateQueries({ queryKey: ["configs"], exact: true });
      toast({ title: "Saved", description: `${detail.title} was written to disk.` });
      onSaved?.(detail);
    },
    onError: (error) => toast({ variant: "destructive", title: "Save failed", description: configErrorMessage(error) }),
  });

  // With unsaved edits, the blocker above asks before this navigates.
  const switchConfig = (id: string) => {
    if (id !== saved.id) onSwitchConfig?.(id);
  };

  const removeRule = async (entry: FormEntry) => {
    if (!entry.rule) return;
    const { list, id } = entry.rule;
    const confirmed = await confirm({
      title: `Delete ${entry.label}?`,
      description: "Its id goes with it: a rule added later gets a new id. Nothing is written until you save.",
      confirmLabel: "Delete rule",
    });
    if (!confirmed) return;
    setDraft((current) => deleteRule(current, list, id));
    setOpenKey(null);
  };

  const pickSample = (value: string) => {
    if (value === UPLOAD) fileInput.current?.click();
    else setSample({ fixtureId: value });
  };

  const addToList = (list: RuleList) => {
    const added = addRule(draft, list);
    setDraft(added.data);
    setOpenKey(added.key);
  };
  const form = {
    data: draft,
    onChange: setDraft,
    credentials: credentialsQuery.data?.variables,
    savedData: saved.data,
  };
  const uploadExtension = sampleFileExtension(saved.source_type);

  return (
    <div
      className={cn(
        "flex h-[var(--workspace-height)] flex-col p-4 max-md:h-auto",
        className,
        // A short review still fills a phone's screen, so its buttons are at the bottom.
        reviewing && "max-md:flex-[1_0_auto]",
      )}
    >
      {/* Toolbar */}
      <div
        className={cn(
          "mb-3 flex flex-wrap items-center gap-2.5",
          // On a phone the review's Save stays in reach, at the bottom.
          reviewing &&
            "max-md:sticky max-md:bottom-0 max-md:z-10 max-md:order-last max-md:mb-0 max-md:bg-[var(--bg)] max-md:py-2",
        )}
      >
        {onSwitchConfig ? (
          <Select value={saved.id} onValueChange={switchConfig}>
            <SelectTrigger className="w-60" aria-label="Rule config">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {configs.map((c) => (
                <SelectItem key={c.id} value={c.id}>
                  {c.title}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        ) : (
          <span className="max-w-60 truncate text-sm font-semibold text-[var(--ink)]">{saved.title}</span>
        )}
        <span className="text-xs text-[var(--ink-faint)]">{sourceLabel(saved.source_type)}</span>

        {review && (
          <Button
            size="sm"
            variant="outline"
            onClick={() => {
              // The rules are read as a whole there, not asked about.
              if (reviewing) setStep("summary");
              setView(reviewing ? "rules" : "review");
            }}
          >
            {reviewing ? "Edit rules" : "Back to review"}
          </Button>
        )}
        <div className={cn("flex flex-wrap items-center gap-2 lg:ml-4", reviewing && "hidden")}>
          {isNew ? (
            <Select
              value={folderDocument ?? preview?.folder?.document ?? ""}
              onValueChange={(document) => {
                setFolderDocument(document);
                runPreview(draft, document);
              }}
            >
              <SelectTrigger className="w-72" aria-label="Document in your folder">
                <SelectValue placeholder="Previewing your folder…" />
              </SelectTrigger>
              <SelectContent>
                {preview?.folder?.documents.map((doc) => (
                  <SelectItem key={doc} value={doc}>
                    {doc}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          ) : (
          <Select
            value={sample === null ? "" : "fixtureId" in sample ? sample.fixtureId : UPLOAD}
            onValueChange={pickSample}
          >
            <SelectTrigger className="w-72" aria-label="Sample">
              <SelectValue placeholder={samplesQuery.isPending ? "Loading samples…" : "Choose a sample…"}>
                {sample && "file" in sample ? `Upload: ${sample.file.name}` : undefined}
              </SelectValue>
            </SelectTrigger>
            <SelectContent>
              {samples?.fixtures.map((f) => (
                <SelectItem key={f} value={f}>
                  {f}
                </SelectItem>
              ))}
              {samples?.accepts_upload && <SelectItem value={UPLOAD}>Upload…</SelectItem>}
            </SelectContent>
          </Select>
          )}
          <input
            ref={fileInput}
            type="file"
            className="hidden"
            accept={uploadExtension ?? undefined}
            onChange={(event) => {
              const file = event.target.files?.[0];
              if (file) setSample({ file });
              event.target.value = "";
            }}
          />
          <Button
            size="sm"
            variant="outline"
            disabled={(isNew ? !folder : sample === null) || previewing}
            onClick={() => runPreview(draft)}
          >
            {previewing ? "Previewing…" : "Preview"}
          </Button>
        </div>

        <div className="ml-auto flex flex-wrap items-center gap-3">
          {toolbarEnd}
          {errors.length > 0 ? (
            <span className="text-xs text-[var(--fail)]">{plural(errors.length, "error")} to fix before saving</span>
          ) : (
            dirty && (
              <span className="text-xs text-[var(--warn)]">{isNew ? "Not saved yet" : "Unsaved changes"}</span>
            )
          )}
          <Button
            size="sm"
            // Saving is from the summary or the review, where the whole config
            // can be read, not from the middle of the questions.
            disabled={(!reviewing && asking !== null) || !dirty || errors.length > 0 || saveMutation.isPending}
            onClick={() => saveMutation.mutate()}
          >
            {saveMutation.isPending ? "Saving…" : saveLabel}
          </Button>
        </div>
      </div>

      {reviewing ? (
        <div className="flex min-h-0 flex-1 flex-col overflow-hidden rounded-lg border border-[var(--border)] bg-[var(--bg)] max-md:overflow-visible">
          {review({
            draft,
            setDraft,
            preview,
            current: previewed !== null && sameConfig(previewed.data, draft),
            error: folderError ? configErrorMessage(folderError) : null,
            retry: () => void folderPreview.refetch(),
          })}
        </div>
      ) : (
      <div className="flex min-h-0 flex-1 overflow-hidden max-md:flex-col rounded-lg border border-[var(--border)] bg-[var(--surface)]">
        {/* The rules: guided questions, or the summary */}
        <div className="md:w-[min(440px,40%)] shrink-0 overflow-y-auto border-r border-[var(--border)]">
          {asking !== null ? (
            <GuidedQuestions questions={questions} step={asking} onStep={setStep} errorKeys={errorKeys} {...form} />
          ) : (
            <RulesSummary
              schema={schema}
              data={draft}
              onChange={setDraft}
              openKey={openKey}
              errorKeys={errorKeys}
              onOpen={(key) => setOpenKey(key === openKey ? null : key)}
              onAddRule={addToList}
              onStartOver={questions.length ? () => setStep(0) : undefined}
            />
          )}
        </div>

        {/* Graph, with the slide-over, inspect panel and table drawer over it */}
        <div className="relative min-w-0 flex-1 overflow-hidden max-md:min-h-[28rem]">
          {/* Kept clear of the slide-over and the drawer's bar, so neither hides part of the graph (#79). */}
          <div className={cn("flex h-full flex-col", openEntry && "pl-[min(400px,100%)]", preview && "pb-[33px]")}>
            {preview && <UnreadPanel preview={preview} />}
            <div className="relative min-h-0 flex-1">
              {graph ? (
                graph.nodes.length > 0 ? (
                  <>
                    <PreviewGraphCanvas graph={graph} showNames={showNames} onSelect={setSelection} />
                    <div className="absolute top-3 right-3 z-10 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 py-1.5 text-[11px] shadow-lg">
                      <EdgeNamesToggle checked={showNames} onChange={setShowNames} />
                    </div>
                  </>
                ) : (
                  <Centered>{isNew ? "This document produced no entities with this draft." : "This sample produced no entities with this config."}</Centered>
                )
              ) : isNew ? (
                <Centered>
                  {previewing
                    ? "Previewing your folder…"
                    : "Click Preview to see what this draft extracts from your folder."}
                </Centered>
              ) : (
                <Centered>Pick a sample and click Preview to see what this config extracts.</Centered>
              )}
            </div>
          </div>

          {openEntry && (
            <aside
              aria-label={`Edit ${openEntry.label}`}
              className="absolute inset-y-0 left-0 z-10 flex w-[min(400px,100%)] flex-col border-r border-[var(--border)] bg-[var(--surface)] shadow-lg"
            >
              <div className="flex items-center gap-2 border-b border-[var(--border)] px-4 py-2.5">
                <div className="min-w-0">
                  <div className="text-[11px] text-[var(--ink-faint)]">{openEntry.group}</div>
                  <div className="truncate text-sm font-semibold">{openEntry.label}</div>
                </div>
                <div className="ml-auto flex gap-0.5">
                  {openEntry.rule && (
                    <Button
                      variant="ghost"
                      size="icon"
                      title="Delete rule"
                      className="text-[var(--ink-faint)] hover:text-[var(--fail)]"
                      onClick={() => removeRule(openEntry)}
                    >
                      <Trash2 size={15} />
                    </Button>
                  )}
                  <Button
                    variant="ghost"
                    size="icon"
                    title="Close"
                    className="text-[var(--ink-faint)]"
                    onClick={() => setOpenKey(null)}
                  >
                    <X size={16} />
                  </Button>
                </div>
              </div>
              <div className="flex-1 overflow-y-auto px-4 py-3">
                <SettingEditor key={openEntry.key} entry={openEntry} setting={openSetting} {...form} />
              </div>
            </aside>
          )}

          {selection && <InspectPanel selection={selection} onClose={() => setSelection(null)} />}

          {preview && (
            <TableDrawer
              preview={preview}
              open={drawerOpen}
              onToggle={() => setDrawerOpen((o) => !o)}
              // Beside an open form, not over its lower fields.
              className={openEntry ? "left-[min(400px,100%)]" : "left-0"}
            />
          )}
        </div>
        {beside?.(draft, setDraft)}
      </div>
      )}
    </div>
  );
}

function Centered({ children }: { children: React.ReactNode }) {
  return (
    <div className="flex h-full items-center justify-center px-8 text-center text-sm text-[var(--ink-faint)]">
      {children}
    </div>
  );
}
