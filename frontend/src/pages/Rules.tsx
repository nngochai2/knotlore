/** The Rules page (#11; spec §9; ADR-0024, ADR-0042): edit a rule config
 * through forms generated from its JSON Schema, preview what it extracts
 * from a sample, and save.
 *
 * Layout (ADR-0042): a toolbar (config, sample, Preview, Save) over a
 * narrow left rail and the preview graph. Clicking a rail entry opens its
 * form in a slide-over over the graph; clicking a graph element opens an
 * inspect panel; "View as table" opens a drawer over the graph's bottom.
 *
 * Edits stay in page state until Save writes the whole config. Preview
 * sends the unsaved edits, so the graph shows what the form says, not
 * what's on disk.
 *
 * The config last open, and each config's sample, preview, open form and
 * table drawer, are page state (#141, ADR-0045): moving to another tab and
 * back restores them. Unsaved edits aren't kept: leaving with them asks
 * first, and leaving discards them. */
import { useEffect, useMemo, useRef, useState } from "react";
import { useBlocker, useNavigate, useParams, useSearchParams } from "react-router-dom";
// PROTOTYPE (throwaway, #rules-ux): variants of the settings editor behind ?variant=
import { PrototypeSwitcher } from "@/components/prototype-switcher";
import { VariantA, nameA } from "@/pages/rules-prototype/VariantA";
import { VariantB, nameB } from "@/pages/rules-prototype/VariantB";
import { VariantC, nameC } from "@/pages/rules-prototype/VariantC";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, Trash2, X } from "lucide-react";

import {
  configErrorMessage,
  getConfig,
  getCredentialStatus,
  listConfigs,
  listSamples,
  previewConfig,
  updateConfig,
  type ConfigData,
  type ConfigDetail,
  type Sample,
} from "@/api/configs";
import { apiErrorMessage } from "@/api/http";
import { useConfirm } from "@/components/confirm-dialog";
import { EdgeNamesToggle } from "@/components/graph-panels";
import { PreviewGraphCanvas, type GraphSelection } from "@/components/preview-graph-canvas";
import { InspectPanel, TableDrawer } from "@/components/preview-panels";
import { RuleForm } from "@/components/rule-form";
import { Button } from "@/components/ui/button";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { usePageState } from "@/hooks/use-page-state";
import { toast } from "@/hooks/use-toast";
import { configErrors } from "@/lib/form-schema";
import { toPreviewGraph, type PreviewResult } from "@/lib/preview-graph";
import {
  addRule,
  deleteRule,
  entryKeysWithErrors,
  railEntries,
  RULE_LISTS,
  sameConfig,
  type JsonSchema,
  type RailEntry,
} from "@/lib/rule-rail";
import { sampleFileExtension, sourceLabel } from "@/lib/registry";
import { leavingLosesEdits, openingConfigId, rulesPageState } from "@/lib/rules-page";
import { cn, plural } from "@/lib/utils";

export function Rules() {
  const { configId } = useParams();
  const [prototypeParams] = useSearchParams();
  const variant = prototypeParams.get("variant");
  const navigate = useNavigate();
  const configsQuery = useQuery({ queryKey: ["configs"], queryFn: listConfigs });
  const configs = configsQuery.data?.configs ?? [];

  // /rules opens the config the user last had open, or the first.
  const [lastConfigId, setLastConfigId] = usePageState<string | undefined>("rules.configId", undefined);
  const openingId = openingConfigId(configs, lastConfigId);
  useEffect(() => {
    if (configId === undefined && openingId) navigate(`/rules/${openingId}`, { replace: true });
  }, [configId, openingId, navigate]);

  const detailQuery = useQuery({
    queryKey: ["configs", configId],
    queryFn: () => getConfig(configId!),
    enabled: configId !== undefined,
  });

  const loadedId = detailQuery.data?.id;
  useEffect(() => {
    if (loadedId !== undefined) setLastConfigId(loadedId);
  }, [loadedId, setLastConfigId]);

  const state = rulesPageState(
    { isError: configsQuery.isError, isSuccess: configsQuery.isSuccess, count: configs.length },
    { isError: detailQuery.isError, hasData: detailQuery.data !== undefined },
  );
  if (state === "configs-error") {
    return (
      <ErrorMessage onRetry={() => configsQuery.refetch()}>
        Couldn't load configs: {apiErrorMessage(configsQuery.error)}
      </ErrorMessage>
    );
  }
  if (state === "no-configs") {
    return <Message>No rule configs yet. Add a YAML file to the configs folder to edit it here.</Message>;
  }
  if (state === "config-error") {
    return (
      <ErrorMessage onRetry={() => detailQuery.refetch()}>
        Couldn't load this config: {apiErrorMessage(detailQuery.error)}
      </ErrorMessage>
    );
  }
  // `!detailQuery.data` narrows the type for the editor; it holds whenever
  // the state is "loading".
  if (state === "loading" || !detailQuery.data) return <Message>Loading…</Message>;

  // Keyed by config, so switching config starts a fresh draft.
  if (variant && !import.meta.env.PROD) {
    const props = { config: detailQuery.data };
    const k = `${detailQuery.data.id}-${variant}`;
    return (
      <>
        <PrototypeConfigPicker configs={configs} current={detailQuery.data.id} variant={variant} />
        {variant === "A" && <VariantA key={k} {...props} />}
        {variant === "B" && <VariantB key={k} {...props} />}
        {variant === "C" && <VariantC key={k} {...props} />}
        <PrototypeSwitcher variants={[{ key: "A", name: nameA }, { key: "B", name: nameB }, { key: "C", name: nameC }]} />
      </>
    );
  }
  return <RulesEditor key={detailQuery.data.id} saved={detailQuery.data} configs={configs} />;
}

function Message({ children }: { children: React.ReactNode }) {
  return <p className="pt-4 text-sm text-[var(--ink-faint)]">{children}</p>;
}

/** A load failure with Retry, styled like the Instances page's. */
function ErrorMessage({ children, onRetry }: { children: React.ReactNode; onRetry: () => void }) {
  return (
    <p className="pt-4 text-sm text-[var(--fail)]">
      {children}{" "}
      <button type="button" className="cursor-pointer underline" onClick={onRetry}>
        Retry
      </button>
    </p>
  );
}

const UPLOAD = "__upload__";

function RulesEditor({ saved, configs }: { saved: ConfigDetail; configs: { id: string; title: string }[] }) {
  const navigate = useNavigate();
  const confirm = useConfirm();
  const queryClient = useQueryClient();
  const schema = saved.json_schema as JsonSchema;

  const [draft, setDraft] = useState<ConfigData>(saved.data);
  // Page state, per config (#141). The draft above isn't: see the header.
  const scope = `rules:${saved.id}`;
  const [openKey, setOpenKey] = usePageState<string | null>(`${scope}.openKey`, null);
  const [sample, setSample] = usePageState<Sample | null>(`${scope}.sample`, null);
  const [selection, setSelection] = useState<GraphSelection>(null);
  const [drawerOpen, setDrawerOpen] = usePageState(`${scope}.drawerOpen`, false);
  const [showNames, setShowNames] = usePageState("rules.showNames", true);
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

  const dirty = !sameConfig(draft, saved.data);
  const entries = useMemo(() => railEntries(saved.source_type, draft, schema), [saved.source_type, draft, schema]);
  const errors = useMemo(() => configErrors(schema, draft), [schema, draft]);
  const errorKeys = useMemo(
    () => entryKeysWithErrors(saved.source_type, draft, errors),
    [saved.source_type, draft, errors],
  );
  const openEntry = entries.find((e) => e.key === openKey) ?? null;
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

  const samplesQuery = useQuery({ queryKey: ["configs", saved.id, "samples"], queryFn: () => listSamples(saved.id) });
  const samples = samplesQuery.data;
  // Default to the first fixture, so Preview works straight away; the same
  // when a kept fixture is no longer in the list.
  const sampleGone =
    sample !== null && "fixtureId" in sample && samples !== undefined && !samples.fixtures.includes(sample.fixtureId);
  useEffect(() => {
    if ((sample === null || sampleGone) && samples?.fixtures[0]) setSample({ fixtureId: samples.fixtures[0] });
  }, [sample, sampleGone, samples, setSample]);

  // Only an Azure DevOps config names variables; re-checked after each save.
  const credentialsQuery = useQuery({
    queryKey: ["configs", saved.id, "credentials"],
    queryFn: () => getCredentialStatus(saved.id),
    enabled: saved.source_type === "azure_devops",
  });

  const previewMutation = useMutation({
    mutationFn: (data: ConfigData) => previewConfig(saved.id, sample!, data),
    onSuccess: (result, data) => {
      setPreviewed({ result, data });
      setSelection(null);
    },
    onError: (error) => toast({ variant: "destructive", title: "Preview failed", description: configErrorMessage(error) }),
  });

  const saveMutation = useMutation({
    mutationFn: () => updateConfig(saved.id, draft),
    onSuccess: (detail) => {
      queryClient.setQueryData(["configs", saved.id], detail);
      queryClient.invalidateQueries({ queryKey: ["configs", saved.id, "credentials"] });
      queryClient.invalidateQueries({ queryKey: ["configs"], exact: true });
      toast({ title: "Saved", description: `${detail.title} was written to disk.` });
    },
    onError: (error) => toast({ variant: "destructive", title: "Save failed", description: configErrorMessage(error) }),
  });

  // With unsaved edits, the blocker above asks before this navigates.
  const switchConfig = (id: string) => {
    if (id !== saved.id) navigate(`/rules/${id}`);
  };

  const removeRule = async (entry: RailEntry) => {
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

  const groups = groupBy(entries, (e) => e.group);
  // A docx rule list shows even when empty, so its first rule can be added.
  if (saved.source_type === "docx") for (const { group } of RULE_LISTS) if (!groups.has(group)) groups.set(group, []);
  const uploadExtension = sampleFileExtension(saved.source_type);

  return (
    <div className="flex h-[calc(100vh-6.5rem)] flex-col">
      {/* Toolbar */}
      <div className="mb-3 flex items-center gap-2.5">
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
        <span className="text-xs text-[var(--ink-faint)]">{sourceLabel(saved.source_type)}</span>

        <div className="ml-4 flex items-center gap-2">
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
            disabled={sample === null || previewMutation.isPending}
            onClick={() => previewMutation.mutate(draft)}
          >
            {previewMutation.isPending ? "Previewing…" : "Preview"}
          </Button>
        </div>

        <div className="ml-auto flex items-center gap-3">
          {errors.length > 0 ? (
            <span className="text-xs text-[var(--fail)]">{plural(errors.length, "error")} to fix before saving</span>
          ) : (
            dirty && <span className="text-xs text-[var(--warn)]">Unsaved changes</span>
          )}
          <Button
            size="sm"
            disabled={!dirty || errors.length > 0 || saveMutation.isPending}
            onClick={() => saveMutation.mutate()}
          >
            {saveMutation.isPending ? "Saving…" : "Save"}
          </Button>
        </div>
      </div>

      <div className="flex min-h-0 flex-1 overflow-hidden rounded-lg border border-[var(--border)] bg-[var(--surface)]">
        {/* Left rail */}
        <nav aria-label="Rules" className="w-56 shrink-0 overflow-y-auto border-r border-[var(--border)] py-2">
          {[...groups].map(([group, groupEntries]) => {
            const list = RULE_LISTS.find((l) => l.group === group)?.list;
            return (
              <div key={group} className="mb-2">
                <div className="flex items-center justify-between px-3 py-1">
                  <span className="text-[11px] font-semibold tracking-wide text-[var(--ink-faint)] uppercase">
                    {group}
                  </span>
                  {list && (
                    <Button
                      variant="ghost"
                      size="icon"
                      title={`Add to ${group.toLowerCase()}`}
                      className="size-6 text-[var(--ink-faint)] hover:text-[var(--accent)]"
                      onClick={() => {
                        const added = addRule(draft, list);
                        setDraft(added.data);
                        setOpenKey(added.key);
                      }}
                    >
                      <Plus size={14} />
                    </Button>
                  )}
                </div>
                {groupEntries.map((entry) => (
                  <button
                    key={entry.key}
                    type="button"
                    onClick={() => setOpenKey(entry.key === openKey ? null : entry.key)}
                    className={cn(
                      "flex w-full cursor-pointer items-center gap-2 px-3 py-1.5 text-left text-[13px]",
                      entry.key === openKey
                        ? "bg-[var(--accent-soft)] font-semibold text-[var(--accent-ink)]"
                        : "text-[var(--ink)] hover:bg-[var(--bg)]",
                    )}
                  >
                    <span className="truncate">{entry.label}</span>
                    {errorKeys.has(entry.key) && (
                      <span
                        className="ml-auto size-1.5 shrink-0 rounded-full bg-[var(--fail)]"
                        title="Has errors"
                        aria-label="Has errors"
                      />
                    )}
                  </button>
                ))}
                {list && groupEntries.length === 0 && (
                  <p className="px-3 py-1 text-xs text-[var(--ink-faint)]">None yet.</p>
                )}
              </div>
            );
          })}
        </nav>

        {/* Graph, with the slide-over, inspect panel and table drawer over it */}
        <div className="relative min-w-0 flex-1">
          {/* Kept clear of the slide-over and the drawer's bar, so neither hides part of the graph (#79). */}
          <div className={cn("h-full", openEntry && "pl-[440px]", preview && "pb-[33px]")}>
            {graph ? (
              graph.nodes.length > 0 ? (
                <>
                  <PreviewGraphCanvas graph={graph} showNames={showNames} onSelect={setSelection} />
                  <div className="absolute top-3 right-3 z-10 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 py-1.5 text-[11px] shadow-lg">
                    <EdgeNamesToggle checked={showNames} onChange={setShowNames} />
                  </div>
                </>
              ) : (
                <Centered>This sample produced no entities with this config.</Centered>
              )
            ) : (
              <Centered>Pick a sample and click Preview to see what this config extracts.</Centered>
            )}
          </div>

          {openEntry && (
            <aside
              aria-label={`Edit ${openEntry.label}`}
              className="absolute inset-y-0 left-0 z-10 flex w-[440px] flex-col border-r border-[var(--border)] bg-[var(--surface)] shadow-lg"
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
                <RuleForm
                  key={openEntry.key}
                  entry={openEntry}
                  data={draft}
                  onChange={setDraft}
                  credentials={credentialsQuery.data?.variables}
                  savedData={saved.data}
                />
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
              className={openEntry ? "left-[440px]" : "left-0"}
            />
          )}
        </div>
      </div>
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

function groupBy<T>(items: T[], key: (item: T) => string): Map<string, T[]> {
  const groups = new Map<string, T[]>();
  for (const item of items) {
    const k = key(item);
    groups.set(k, [...(groups.get(k) ?? []), item]);
  }
  return groups;
}

/** PROTOTYPE (throwaway): switch config without leaving the variant. */
function PrototypeConfigPicker({ configs, current, variant }: { configs: { id: string; title: string }[]; current: string; variant: string }) {
  const navigate = useNavigate();
  return (
    <div className="flex gap-2 pt-3 text-xs">
      {configs.map((c) => (
        <button
          key={c.id}
          type="button"
          onClick={() => navigate(`/rules/${c.id}?variant=${variant}`)}
          className={c.id === current ? "rounded-full bg-[var(--accent-soft)] px-3 py-1 text-[var(--accent-ink)]" : "rounded-full px-3 py-1 text-[var(--ink-muted)] hover:bg-[var(--surface-2)]"}
        >
          {c.title}
        </button>
      ))}
    </div>
  );
}
