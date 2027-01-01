/** Step 3's config part (#152): the configs for this source as cards, a
 * preview of the selected one against the user's folder, and the way into
 * the Rules editor's side panel. See `lib/ingest-config.ts`.
 *
 * For an Obsidian or Word folder it also suggests rules from the folder
 * (#153): the main action when the source has no config, a secondary one
 * beside the cards otherwise. See `lib/suggest.ts`. */
import { useEffect } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  createConfig,
  folderPreviewError,
  getConfigTemplate,
  previewFolder,
  suggestConfig,
  type ConfigSummary,
} from "@/api/configs";
import { ApiError, apiErrorMessage } from "@/api/http";
import type { Instance } from "@/api/instances";
import { Button } from "@/components/ui/button";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { useDebouncedValue } from "@/hooks/use-debounced-value";
import { usePageState } from "@/hooks/use-page-state";
import { toast } from "@/hooks/use-toast";
import { hasFolderPath } from "@/lib/folder-change";
import {
  configCards,
  folderPreviewKey,
  folderPreviewSummary,
  previewDocumentFor,
  startFromDefaultRules,
  type PickedDocument,
} from "@/lib/ingest-config";
import { startGuided } from "@/lib/rules-page";
import { entityTypeName } from "@/lib/type-names";
import { canSuggest, suggestedDraft, type SuggestedDraft } from "@/lib/suggest";
import { cn, plural } from "@/lib/utils";

/** How long the path has to stay unchanged before it's previewed. */
const PATH_SETTLE_MS = 600;

export function ConfigStep({
  sourceType,
  sourcePath,
  ready,
  configs,
  configsLoading,
  instances,
  configId,
  onSelect,
  onEditRules,
  onSuggested,
  instanceName,
  chosenStyle,
  uploaded = false,
  neverRan = false,
}: {
  sourceType: string;
  sourcePath: string;
  /** Source, destination and path are in (`configStepReady`). */
  ready: boolean;
  configs: ConfigSummary[];
  configsLoading: boolean;
  instances: Pick<Instance, "last_config_id" | "last_run_at">[];
  configId: string;
  onSelect: (id: string) => void;
  onEditRules: (id: string) => void;
  /** Opens a draft suggested from the folder in the side panel. */
  onSuggested: (draft: SuggestedDraft) => void;
  /** What a config made from the default rules is named after. */
  instanceName: string;
  chosenStyle: string;
  /** The folder holds uploaded files, and is spoken of as those (#213). */
  uploaded?: boolean;
  /** An upload source that never ran: its own files are the thing to suggest
   * from, before any rules other documents were read with. */
  neverRan?: boolean;
}) {
  const queryClient = useQueryClient();
  const cards = configCards(configs, sourceType, instances);

  const defaultRules = useMutation({
    mutationFn: () =>
      startFromDefaultRules(
        {
          getTemplate: getConfigTemplate,
          createConfig: async (body) => {
            const detail = await createConfig(body);
            queryClient.setQueryData(["configs", detail.id], detail);
            startGuided(detail.id, false);
            return detail;
          },
          selectConfig: onSelect,
          openPanel: onEditRules,
        },
        { sourceType, instanceName, takenIds: configs.map((c) => c.id) },
      ),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["configs"], exact: true }),
    onError: (error) =>
      toast({ variant: "destructive", title: "Couldn't create the config", description: apiErrorMessage(error) }),
  });

  const path = sourcePath.trim();
  const suggest = useMutation({
    mutationFn: () => suggestConfig(sourceType, path),
    onSuccess: (result) => {
      const draft = suggestedDraft(result, {
        instanceName,
        takenIds: configs.map((c) => c.id),
        sourcePath: path,
        uploaded,
      });
      startGuided(draft.detail.id, true);
      onSuggested(draft);
    },
    onError: (error) =>
      toast({
        variant: "destructive",
        title: "Couldn't suggest rules",
        description: folderPreviewError(error)?.message ?? apiErrorMessage(error),
      }),
  });
  const suggestable = canSuggest(sourceType);

  if (!ready) {
    return (
      <p className="text-sm text-[var(--ink-muted)]">Enter the path to see the rules for this source.</p>
    );
  }
  if (configsLoading) return <p className="text-sm text-[var(--ink-faint)]">Loading configs…</p>;

  if (cards.length === 0) {
    return (
      <div className="rounded-lg border border-dashed border-[var(--border)] p-4">
        <p className="text-sm text-[var(--ink)]">There are no rules for this source yet.</p>
        <p className="mt-1 text-xs text-[var(--ink-muted)]">
          {suggestable
            ? `Knotlore can read a sample of your ${uploaded ? "files" : "folder"} and suggest rules, with what each one is based on. You review them before anything is saved.`
            : "Start from the default rules, then fit them to your folder in the editor that opens."}
        </p>
        <div className="mt-3 flex flex-wrap gap-2">
          {suggestable && (
            <Button size="sm" disabled={suggest.isPending} onClick={() => suggest.mutate()}>
              {suggest.isPending
                ? `Reading your ${uploaded ? "files" : "folder"}…`
                : `Suggest rules from ${uploaded ? "these files" : "my folder"}`}
            </Button>
          )}
          {!uploaded && (
            <Button
              size="sm"
              variant={suggestable ? "outline" : "default"}
              disabled={defaultRules.isPending}
              onClick={() => defaultRules.mutate()}
            >
              {defaultRules.isPending ? "Creating…" : "Start from the default rules for this source"}
            </Button>
          )}
        </div>
        {uploaded && (
          // Default rules often read little of one's own documents.
          <button
            type="button"
            className="mt-2 cursor-pointer text-xs text-[var(--ink-muted)] underline"
            disabled={defaultRules.isPending}
            onClick={() => defaultRules.mutate()}
          >
            {defaultRules.isPending ? "Creating…" : "or start from the default rules"}
          </button>
        )}
      </div>
    );
  }

  const selected = cards.find((c) => c.id === configId) ?? null;
  return (
    <div className="space-y-4">
      {suggestable && (
        <div className={cn("flex", neverRan ? "justify-start" : "justify-end")}>
          <Button
            size="sm"
            variant={neverRan ? "default" : "outline"}
            disabled={suggest.isPending}
            onClick={() => suggest.mutate()}
          >
            {suggest.isPending
              ? `Reading your ${uploaded ? "files" : "folder"}…`
              : `Suggest from ${uploaded ? "these files" : "this folder"}`}
          </Button>
        </div>
      )}
      {neverRan && <p className="text-xs text-[var(--ink-muted)]">Or use rules made for other sources:</p>}
      <div role="group" aria-label="Rules" className="grid grid-cols-[repeat(auto-fill,minmax(200px,1fr))] gap-2.5">
        {cards.map((card) => {
          const chosen = card.id === configId;
          return (
            <button
              key={card.id}
              type="button"
              aria-pressed={chosen}
              onClick={() => onSelect(card.id)}
              className={cn(
                "rounded-lg border px-3.5 py-2.5 text-left text-sm transition-colors",
                chosen ? chosenStyle : "border-[var(--border)] text-[var(--ink)] hover:border-[var(--accent)]",
              )}
            >
              <span className="block truncate">{card.title}</span>
              <span className="mt-0.5 block text-xs font-normal text-[var(--ink-muted)]">
                {plural(card.ruleCount, "rule")} ·{" "}
                {card.lastUsedAt ? `last used ${new Date(card.lastUsedAt).toLocaleDateString()}` : "not used yet"}
              </span>
            </button>
          );
        })}
      </div>

      {selected && (
        <div className="rounded-lg border border-[var(--border)] bg-[var(--bg)] p-4">
          <div className="mb-3 flex items-center gap-3">
            <h3 className="min-w-0 truncate text-sm font-semibold">{selected.title}</h3>
            <Button size="sm" variant="outline" className="ml-auto" onClick={() => onEditRules(selected.id)}>
              Edit rules
            </Button>
          </div>
          {hasFolderPath(sourceType) ? (
            <FolderPreview configId={selected.id} sourcePath={sourcePath} uploaded={uploaded} />
          ) : (
            <p className="text-xs text-[var(--ink-muted)]">
              A preview against your project isn&apos;t available here. Edit rules previews them against the sample
              project.
            </p>
          )}
        </div>
      )}
    </div>
  );
}

/** What the selected config extracts from the user's folder: counts by
 * entity type across it, and a few nodes from one document. A dry run on the
 * server: nothing is written (#152). */
function FolderPreview({ configId, sourcePath, uploaded }: { configId: string; sourcePath: string; uploaded: boolean }) {
  const path = useDebouncedValue(sourcePath.trim(), PATH_SETTLE_MS);
  const [picked, setPicked] = usePageState<PickedDocument>("ingest.previewDocument", null);
  const document = previewDocumentFor(picked, path);

  const query = useQuery({
    queryKey: folderPreviewKey(configId, path, document),
    queryFn: () => previewFolder(configId, path, document),
    enabled: path !== "",
    retry: false,
    staleTime: 30_000,
  });

  // A picked document this config doesn't read (another config, or gone):
  // fall back to the folder's first.
  const missingDocument = document !== null && query.error instanceof ApiError && query.error.status === 404;
  useEffect(() => {
    if (missingDocument) setPicked(null);
  }, [missingDocument, setPicked]);

  // Still typing: what's shown would be for a folder the field no longer names.
  const settling = sourcePath.trim() !== path;
  if (path === "" || settling || (query.isPending && query.fetchStatus !== "idle")) {
    return <p className="text-xs text-[var(--ink-faint)]">Previewing your {uploaded ? "files" : "folder"}…</p>;
  }
  if (query.isError) {
    const folder = folderPreviewError(query.error);
    return (
      <div role="alert" className="rounded-md bg-[var(--fail-soft)] p-2.5 text-sm text-[var(--fail)]">
        {folder ? folder.message : `Couldn't preview this folder: ${apiErrorMessage(query.error)}`}
      </div>
    );
  }
  if (!query.data) return null;

  const result = query.data;
  const summary = folderPreviewSummary(result);
  const documents = result.folder?.documents ?? [];
  return (
    <div className={cn("space-y-3", query.isFetching && "opacity-60")} aria-busy={query.isFetching}>
      <div>
        <p className="text-xs text-[var(--ink-muted)]">
          Across {plural(summary.documentCount, "document")} {uploaded ? "you uploaded" : "in your folder"}
          {summary.counts.length === 0 && ", this config extracts nothing"}:
        </p>
        <ul className="mt-1.5 flex flex-wrap gap-1.5">
          {summary.counts.map(([type, count]) => (
            <li
              key={type}
              className="rounded-full bg-[var(--surface-2)] px-2.5 py-0.5 text-xs font-medium text-[var(--ink)]"
            >
              {plural(count, entityTypeName(type).toLowerCase())}
            </li>
          ))}
        </ul>
      </div>

      <div>
        <Select
          value={result.folder?.document ?? ""}
          onValueChange={(value) => setPicked({ sourcePath: path, document: value })}
        >
          <SelectTrigger className="h-8 w-full max-w-md text-xs" aria-label="Document to preview">
            <SelectValue placeholder="Choose a document…" />
          </SelectTrigger>
          <SelectContent>
            {documents.map((doc) => (
              <SelectItem key={doc} value={doc}>
                {doc}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        {summary.sample.length === 0 ? (
          <p className="mt-2 text-xs text-[var(--ink-faint)]">This document produced no entities with this config.</p>
        ) : (
          <ul className="mt-2 space-y-1 text-sm">
            {summary.sample.map((entity) => (
              <li key={entity.id} className="flex items-baseline gap-2">
                <span className="truncate text-[var(--ink)]">{entity.name}</span>
                <span className="shrink-0 text-[11px] tracking-wide text-[var(--ink-faint)] uppercase">
                  {entityTypeName(entity.type)}
                </span>
              </li>
            ))}
          </ul>
        )}
        <p className="mt-1.5 text-xs text-[var(--ink-faint)]">
          {summary.moreInDocument > 0 && `${summary.moreInDocument} more in this document · `}
          {plural(result.relationships.length, "relationship")}
        </p>
      </div>
    </div>
  );
}
