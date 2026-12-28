/** The Ingest wizard's config step (#152): choose, preview and edit the
 * config for this source without leaving the wizard.
 *
 * Once the source, destination and path are in, step 3 lists the configs
 * for that source type as cards, previews the selected one against the
 * user's folder, and opens it in the Rules editor in a side panel. With no
 * config yet it offers to start from the source type's default rules. */
import type { QueryClient } from "@tanstack/react-query";

import type { ConfigSummary } from "@/api/configs";
import type { Instance } from "@/api/instances";
import type { PreviewEntity, PreviewResult } from "@/lib/preview-graph";

export type ConfigCard = { id: string; title: string; ruleCount: number; lastUsedAt: string | null };

/** The configs for `sourceType` as step 3's cards: the most recently used by
 * any Instance first (its last run, ADR-0025), then the never-used by title. */
export function configCards(
  configs: ConfigSummary[],
  sourceType: string,
  instances: Pick<Instance, "last_config_id" | "last_run_at">[],
): ConfigCard[] {
  const lastUsed = new Map<string, string>();
  for (const { last_config_id: id, last_run_at: at } of instances) {
    if (!id || !at) continue;
    const seen = lastUsed.get(id);
    if (seen === undefined || at > seen) lastUsed.set(id, at);
  }
  return configs
    .filter((c) => c.source_type === sourceType)
    .map((c) => ({ id: c.id, title: c.title, ruleCount: c.rule_count, lastUsedAt: lastUsed.get(c.id) ?? null }))
    .sort((a, b) => {
      if (a.lastUsedAt !== b.lastUsedAt) {
        if (a.lastUsedAt === null) return 1;
        if (b.lastUsedAt === null) return -1;
        return a.lastUsedAt > b.lastUsedAt ? -1 : 1;
      }
      return a.title.localeCompare(b.title);
    });
}

/** Whether step 3 can show its configs: what they're for is known. A new
 * Instance's name may stay blank, as it's named from the path then. */
export function configStepReady(draft: { sourceType: string; sinks: string[]; sourcePath: string }): boolean {
  return draft.sourceType !== "" && draft.sinks.length > 0 && draft.sourcePath.trim() !== "";
}

/** Mirrors the backend's `auto_instance_name` labels (app/jobs/store.py). */
const AUTO_NAME_LABELS: Record<string, string> = {
  obsidian: "Obsidian vault",
  docx: "Documents folder",
  azure_devops: "Azure DevOps project",
};

/** What a new Instance will be called: the name typed, or what the backend
 * names it from the path when left blank. */
export function instanceNameFor(draft: { name: string; sourceType: string; sourcePath: string }): string {
  const typed = draft.name.trim();
  if (typed) return typed;
  const path = draft.sourcePath.trim().replace(/[/\\]+$/, "");
  const base = path.split(/[/\\]/).pop() || draft.sourcePath;
  return `${AUTO_NAME_LABELS[draft.sourceType] ?? draft.sourceType} — ${base}`;
}

/** The request that creates the Instance. The path is trimmed, as the preview
 * and suggestions trim it: a pasted space would name a folder that isn't there. */
export function newInstanceRequest(draft: { name: string; sourceType: string; sourcePath: string; sinks: string[] }) {
  return {
    name: draft.name.trim() || undefined,
    source_type: draft.sourceType,
    source_path: draft.sourcePath.trim(),
    sinks: draft.sinks,
  };
}

/** A config id (the YAML file's name) from `name`, not one in `taken`. */
export function newConfigId(name: string, taken: string[]): string {
  const base =
    name
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, "-")
      .replace(/^-+|-+$/g, "") || "config";
  const used = new Set(taken);
  if (!used.has(base)) return base;
  let n = 2;
  while (used.has(`${base}-${n}`)) n++;
  return `${base}-${n}`;
}

/** Under the config's own key, so saving the config refreshes it. */
export function folderPreviewKey(configId: string, sourcePath: string, document: string | null) {
  return ["configs", configId, "folder-preview", sourcePath, document] as const;
}

/** The document picked for the preview, kept with the folder it was picked
 * in: another folder has other documents. */
export type PickedDocument = { sourcePath: string; document: string } | null;

export function previewDocumentFor(picked: PickedDocument, sourcePath: string): string | null {
  return picked && picked.sourcePath === sourcePath ? picked.document : null;
}

const SAMPLE_SIZE = 5;

/** Step 3's compact result: counts by entity type across the folder, most
 * first, and a few nodes from the document previewed. */
export function folderPreviewSummary(result: PreviewResult): {
  documentCount: number;
  counts: [string, number][];
  sample: PreviewEntity[];
  moreInDocument: number;
} {
  const counts = Object.entries(result.folder?.entity_counts ?? {}).sort(
    ([a, x], [b, y]) => y - x || a.localeCompare(b),
  );
  return {
    documentCount: result.folder?.documents.length ?? 0,
    counts,
    sample: result.entities.slice(0, SAMPLE_SIZE),
    moreInDocument: Math.max(0, result.entities.length - SAMPLE_SIZE),
  };
}

type Confirm = (options: { title: string; description?: string; confirmLabel?: string }) => Promise<boolean>;

/** Whether the Rules panel may close: with unsaved edits it asks first, in
 * the Rules page's own words (ADR-0016, ADR-0042). */
export async function closeRulesPanel(dirty: boolean, configTitle: string, confirm: Confirm): Promise<boolean> {
  if (!dirty) return true;
  return confirm({
    title: "Discard unsaved changes?",
    description: `Your edits to ${configTitle} haven't been saved.`,
    confirmLabel: "Discard",
  });
}

/** After the panel saves a config: keep it selected, close the panel, and
 * preview the folder again with the saved rules. */
export async function rulesSaved(
  {
    queryClient,
    selectConfig,
    closePanel,
  }: { queryClient: QueryClient; selectConfig: (id: string) => void; closePanel: () => void },
  configId: string,
): Promise<void> {
  selectConfig(configId);
  closePanel();
  await queryClient.invalidateQueries({ queryKey: ["configs", configId, "folder-preview"] });
}

/** "Start from the default rules for this source": saves the source type's
 * template as a new config named after the Instance, selects it and opens
 * it in the panel. */
export async function startFromDefaultRules<Created extends { id: string }>(
  deps: {
    getTemplate: (sourceType: string) => Promise<{ data: Record<string, unknown> }>;
    createConfig: (body: { id: string; source_type: string; data: Record<string, unknown> }) => Promise<Created>;
    selectConfig: (id: string) => void;
    openPanel: (id: string) => void;
  },
  { sourceType, instanceName, takenIds }: { sourceType: string; instanceName: string; takenIds: string[] },
): Promise<Created> {
  const template = await deps.getTemplate(sourceType);
  const created = await deps.createConfig({
    id: newConfigId(instanceName, takenIds),
    source_type: sourceType,
    data: { ...template.data, name: instanceName },
  });
  deps.selectConfig(created.id);
  deps.openPanel(created.id);
  return created;
}
