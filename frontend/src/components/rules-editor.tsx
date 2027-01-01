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
 * Given a `folder`, it previews against that instead of a sample, straight
 * away: a suggested draft (#153), or a source's saved rules under review
 * (#215). A config not saved yet (`isNew`) counts as unsaved until Save
 * creates it with `POST /configs`. */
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

/** Tells one opening's folder previews from an earlier one's: the folder's
 * files can have changed between them. */
let openings = 0;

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
  /** The user's folder, previewed instead of a sample. */
  folder?: string;
  /** Where its page state is kept, if not with the config's own. */
  stateScope?: string;
  /** Keeps Save off, while something it should say first isn't known. */
  saveBlocked?: boolean;
  /** Asked on Save, with the rules to write; false leaves everything as it is. */
  beforeSave?: (
    data: ConfigData,
    counted: Counted,
    abandoned: () => boolean,
    // Says when the save is waiting for the rules to be counted.
    counting: (on: boolean) => void,
  ) => Promise<boolean>;
  /** Counts the times the user asked to leave: a save still being checked
   * then is dropped. A panel adds to it before closing. */
  leaveRef?: { current: number };
  /** Said beside Save. */
  notice?: (state: Counted & { draft: ConfigData; uncounted: "counting" | "failed" | null }) => ReactNode;
  /** The panel's title already names the config, so a phone leaves it out. */
  titled?: boolean;
  /** Extra toolbar actions, before the save status. */
  toolbarEnd?: ReactNode;
  /** With a folder: what it opens on instead of the rules and graph, which
   * "Edit rules" goes to. It is previewed again after each change. */
  review?: (state: ReviewState) => ReactNode;
  /** The Save button's words. */
  saveLabel?: string;
  /** Shown beside the graph, with the draft and a way to change it. */
  beside?: (draft: ConfigData, setDraft: (data: ConfigData) => void) => ReactNode;
  className?: string;
};

export type Counted = Pick<ReviewState, "preview" | "saved" | "current">;

export type ReviewState = {
  draft: ConfigData;
  setDraft: (data: ConfigData) => void;
  preview: PreviewResult | null;
  /** Whether `preview` is of `draft`. */
  current: boolean;
  /** The folder's preview with the saved rules, before any change. */
  saved: PreviewResult | null;
  error: string | null;
  retry: () => void;
  /** Goes from the review to the rules, as the toolbar's button does. */
  editRules: () => void;
};

export function RulesEditor({
  saved,
  configs,
  onSwitchConfig,
  onSaved,
  onDirtyChange,
  isNew = false,
  folder,
  stateScope,
  saveBlocked = false,
  beforeSave,
  notice,
  titled = false,
  leaveRef,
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
  const scope = stateScope ?? editorScope(saved.id, isNew);
  const inFolder = folder !== undefined;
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
  // The folder's document to show: the one picked, or the first.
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
  const ownLeaves = useRef(0);
  const leaves = leaveRef ?? ownLeaves;
  const mounted = useRef(true);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);
  const blocker = useBlocker(({ currentLocation, nextLocation }) =>
    leavingLosesEdits(dirty, currentLocation.pathname, nextLocation.pathname),
  );
  useEffect(() => {
    if (blocker.state !== "blocked") return;
    leaves.current += 1;
    void confirm({
      title: "Discard unsaved changes?",
      description: `Your edits to ${saved.title} haven't been saved.`,
      confirmLabel: "Discard",
    }).then((leave) => (leave ? blocker.proceed() : blocker.reset()));
  }, [blocker, confirm, saved.title, leaves]);

  const samplesQuery = useQuery({
    queryKey: ["configs", saved.id, "samples"],
    queryFn: () => listSamples(saved.id),
    enabled: !inFolder,
  });
  const samples = samplesQuery.data;
  // Default to the first fixture, so Preview works straight away; the same
  // when a kept fixture is no longer in the list.
  const sampleGone =
    sample !== null && "fixtureId" in sample && samples !== undefined && !samples.fixtures.includes(sample.fixtureId);
  useEffect(() => {
    if (!inFolder && (sample === null || sampleGone) && samples?.fixtures[0]) setSample({ fixtureId: samples.fixtures[0] });
  }, [inFolder, sample, sampleGone, samples, setSample]);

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

  // A folder is previewed as soon as it opens and then on each Preview: a
  // query of what was asked for last.
  const [folderRequest, setFolderRequest] = useState<{ data: ConfigData; document: string | null } | null>(
    inFolder ? { data: saved.data, document: null } : null,
  );
  const [opening] = useState(() => ++openings);
  const folderPreview = useQuery({
    queryKey: ["configs", "new", saved.id, "preview", folder, opening, folderRequest],
    queryFn: () => previewNewConfig(saved.source_type, folderRequest!.data, folder ?? "", folderRequest!.document),
    enabled: folderRequest !== null,
    retry: false,
    staleTime: Infinity,
  });
  const [firstBaseline, setBaseline] = useState<PreviewResult | null>(null);
  // The saved rules' preview failed, or an edit's replaced it before it came:
  // they are asked for by themselves.
  const ownBaseline = useQuery({
    queryKey: ["configs", "new", saved.id, "saved", folder, opening],
    queryFn: () => previewNewConfig(saved.source_type, saved.data, folder ?? "", null),
    enabled:
      inFolder && !isNew && firstBaseline === null && folderRequest !== null && !sameConfig(folderRequest.data, saved.data),
    retry: false,
    staleTime: Infinity,
  });
  const baseline = firstBaseline ?? ownBaseline.data ?? null;
  const folderResult = folderPreview.data;
  useEffect(() => {
    if (folderResult === undefined || folderRequest === null) return;
    setPreviewed({ result: folderResult, data: folderRequest.data });
    setSelection(null);
    if (!isNew && sameConfig(folderRequest.data, saved.data)) setBaseline(folderResult);
  }, [folderResult, folderRequest, setPreviewed, isNew, saved.data]);
  const folderError = folderPreview.error;
  useEffect(() => {
    if (folderError) toast({ variant: "destructive", title: "Preview failed", description: configErrorMessage(folderError) });
  }, [folderError]);

  const previewing = inFolder ? folderPreview.isFetching : previewMutation.isPending;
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
    inFolder ? setFolderRequest({ data, document }) : previewMutation.mutate(data);
  const current = previewed !== null && sameConfig(previewed.data, draft);
  const counted: Counted = { preview, saved: baseline, current };
  const uncounted = current
    ? null
    : folderError && folderRequest !== null && sameConfig(folderRequest.data, draft)
      ? "failed"
      : folderPreview.isFetching || (reviewing && stale && previewable)
        ? "counting"
        : null;
  // What the editor holds now, to see whether it moved on during a save.
  const latestDraft = useRef(draft);
  latestDraft.current = draft;

  const [countingSave, setCountingSave] = useState(false);
  const saveMutation = useMutation({
    mutationFn: async () => {
      const asked = leaves.current;
      const abandoned = () => !mounted.current || leaves.current !== asked;
      if (beforeSave && !(await beforeSave(draft, counted, abandoned, setCountingSave))) return null;
      if (abandoned()) return null;
      // Edited while the save was being checked: that isn't what was asked.
      if (!sameConfig(latestDraft.current, draft)) return null;
      return isNew
        ? createConfig({ id: saved.id, source_type: saved.source_type, data: draft })
        : updateConfig(saved.id, draft);
    },
    onSuccess: (detail) => {
      if (detail === null) return;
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

  const toggleView = () => {
    // The rules are read as a whole there, not asked about.
    if (reviewing) setStep("summary");
    setView(reviewing ? "rules" : "review");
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
          <span className={cn("max-w-60 truncate text-sm font-semibold text-[var(--ink)]", titled && "max-md:hidden")}>
            {saved.title}
          </span>
        )}
        <span className={cn("text-xs text-[var(--ink-faint)]", titled && "max-md:hidden")}>
          {sourceLabel(saved.source_type)}
        </span>

        {review && (
          <Button
            size="sm"
            variant="outline"
            onClick={toggleView}
          >
            {reviewing ? "Edit rules" : "Back to review"}
          </Button>
        )}
        <div className={cn("flex flex-wrap items-center gap-2 lg:ml-4", reviewing && "hidden")}>
          {inFolder ? (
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
            disabled={(!inFolder && sample === null) || previewing}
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
            disabled={
              (!reviewing && asking !== null) || !dirty || errors.length > 0 || saveBlocked || saveMutation.isPending
            }
            onClick={() => saveMutation.mutate()}
          >
            {countingSave ? "Counting…" : saveMutation.isPending ? "Saving…" : saveLabel}
          </Button>
        </div>
        {notice && <div className="basis-full">{notice({ ...counted, draft, uncounted })}</div>}
      </div>

      {reviewing ? (
        <div className="flex min-h-0 flex-1 flex-col overflow-hidden rounded-lg border border-[var(--border)] bg-[var(--bg)] max-md:overflow-visible">
          {review({
            draft,
            setDraft,
            preview,
            current,
            saved: baseline,
            error: folderError ? configErrorMessage(folderError) : null,
            retry: () => void folderPreview.refetch(),
            editRules: toggleView,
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
                  <Centered>{inFolder ? "This document produced no entities with this draft." : "This sample produced no entities with this config."}</Centered>
                )
              ) : inFolder ? (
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
