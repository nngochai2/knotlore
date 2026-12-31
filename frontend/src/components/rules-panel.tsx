/** The Rules editor in a side panel over the Ingest wizard (#152): the
 * wizard stays mounted underneath, so none of its state is lost.
 *
 * Saving closes the panel (the caller's `onSaved`). Closing with unsaved
 * edits asks first, in the Rules page's words (ADR-0016, ADR-0042); so does
 * leaving the page, through the editor's own guard. Like any open dialog,
 * the panel isn't kept for a later visit (ADR-0045).
 *
 * Given a `suggested` draft instead of a saved config (#153), it opens that
 * unsaved, previewed against the user's folder, with its suggestions and
 * findings beside the editor; Save creates it. */
import { useCallback, useRef } from "react";
import * as DialogPrimitive from "@radix-ui/react-dialog";
import { useQuery } from "@tanstack/react-query";
import { X } from "lucide-react";

import { getConfig, type ConfigDetail } from "@/api/configs";
import { apiErrorMessage } from "@/api/http";
import { useConfirm } from "@/components/confirm-dialog";
import { DraftReview } from "@/components/draft-review";
import { RulesEditor } from "@/components/rules-editor";
import { SuggestionsList } from "@/components/suggestions-list";
import { Button } from "@/components/ui/button";
import { DialogOverlay } from "@/components/ui/dialog";
import { closeRulesPanel } from "@/lib/ingest-config";
import type { SuggestedDraft } from "@/lib/suggest";
import { cn } from "@/lib/utils";

export function RulesPanel({
  configId,
  suggested,
  configs,
  onClose,
  onSaved,
  saveLabel,
}: {
  /** One of the two: a saved config's id, or a suggested draft. */
  configId?: string;
  suggested?: SuggestedDraft;
  configs: { id: string; title: string }[];
  onClose: () => void;
  onSaved: (detail: ConfigDetail) => void;
  /** The Save button's words on a suggested draft. */
  saveLabel?: string;
}) {
  // A Word draft is reviewed by what it reads (#184).
  const reviewable = suggested?.detail.source_type === "docx";
  const saveWords = reviewable ? saveLabel : undefined;
  const confirm = useConfirm();
  const id = suggested?.detail.id ?? configId ?? "";
  const detailQuery = useQuery({
    queryKey: ["configs", id],
    queryFn: () => getConfig(id),
    enabled: suggested === undefined,
  });
  const detail = suggested?.detail ?? detailQuery.data;
  const dirty = useRef(false);
  const onDirtyChange = useCallback((value: boolean) => {
    dirty.current = value;
  }, []);

  const requestClose = async () => {
    if (await closeRulesPanel(dirty.current, detail?.title ?? id, confirm)) onClose();
  };

  return (
    <DialogPrimitive.Root open onOpenChange={(open) => !open && void requestClose()}>
      {/* No portal: the panel is fixed over the page already, and this way
       * it renders wherever the page does. */}
      <DialogOverlay className="z-40" />
      <DialogPrimitive.Content
        aria-describedby={undefined}
        className={cn(
          "fixed inset-y-0 right-0 z-40 flex w-[min(1180px,94vw)] flex-col border-l border-[var(--border)] bg-[var(--bg)] text-[var(--ink)] shadow-xl",
          reviewable && "max-md:w-full",
        )}
      >
        <div className="flex items-center gap-3 border-b border-[var(--border)] bg-[var(--surface)] px-5 py-3">
          <DialogPrimitive.Title className="text-base font-semibold">
            {suggested ? "Suggested rules" : "Edit rules"}
          </DialogPrimitive.Title>
          <span className="text-xs text-[var(--ink-faint)]">
            {suggested
              ? `Read from your folder. Nothing is saved until you click ${saveWords ?? "Save"}.`
              : "Save to use them in this run. Your wizard stays as you left it."}
          </span>
          <Button
            variant="ghost"
            size="icon"
            title="Close"
            aria-label="Close"
            className="ml-auto text-[var(--ink-faint)]"
            onClick={() => void requestClose()}
          >
            <X size={16} />
          </Button>
        </div>
        <div className="flex min-h-0 flex-1 flex-col overflow-auto">
          {detail ? (
            <RulesEditor
              key={detail.id}
              saved={detail}
              configs={configs}
              onSaved={onSaved}
              onDirtyChange={onDirtyChange}
              className="h-auto min-h-0 flex-1 max-md:flex-none"
              isNew={suggested !== undefined}
              folder={suggested?.sourcePath}
              saveLabel={saveWords}
              review={
                reviewable
                  ? ({ draft, setDraft, preview, current, error, retry }) => (
                      <DraftReview
                        sourcePath={suggested.sourcePath}
                        schema={suggested.detail.json_schema}
                        drafted={suggested.detail.data}
                        draft={draft}
                        onChange={setDraft}
                        suggestions={suggested.suggestions}
                        unmapped={suggested.unmapped}
                        sample={suggested.sample ?? null}
                        preview={preview}
                        current={current}
                        error={error}
                        onRetry={retry}
                      />
                    )
                  : undefined
              }
              beside={
                suggested &&
                ((draft, setDraft) => (
                  <SuggestionsList
                    drafted={suggested.detail.data}
                    schema={suggested.detail.json_schema}
                    suggestions={suggested.suggestions}
                    unmapped={suggested.unmapped}
                    notice={suggested.notice}
                    draft={draft}
                    onChange={setDraft}
                  />
                ))
              }
            />
          ) : detailQuery.isError ? (
            <p className="p-4 text-sm text-[var(--fail)]">
              Couldn&apos;t load this config: {apiErrorMessage(detailQuery.error)}{" "}
              <button type="button" className="cursor-pointer underline" onClick={() => void detailQuery.refetch()}>
                Retry
              </button>
            </p>
          ) : (
            <p className="p-4 text-sm text-[var(--ink-faint)]">Loading…</p>
          )}
        </div>
      </DialogPrimitive.Content>
    </DialogPrimitive.Root>
  );
}
