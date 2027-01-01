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
 * findings beside the editor; Save creates it. Given `reviewOf` (#215), it
 * reviews a source's saved rules on the source's folder; Save updates them. */
import { useCallback, useRef, type ReactNode } from "react";
import * as DialogPrimitive from "@radix-ui/react-dialog";
import { useQuery } from "@tanstack/react-query";
import { X } from "lucide-react";

import { getConfig, type ConfigDetail } from "@/api/configs";
import { apiErrorMessage } from "@/api/http";
import { useConfirm } from "@/components/confirm-dialog";
import { DraftReview } from "@/components/draft-review";
import { RulesEditor, type RulesEditorProps } from "@/components/rules-editor";
import { SuggestionsList } from "@/components/suggestions-list";
import { Button } from "@/components/ui/button";
import { DialogOverlay } from "@/components/ui/dialog";
import { closeRulesPanel } from "@/lib/ingest-config";
import type { SuggestedDraft } from "@/lib/suggest";
import { cn } from "@/lib/utils";

/** Closes the panel, asking first about unsaved edits, then does `then`. */
type CloseThen = (then: () => void) => void;

export type ReviewOf = Pick<RulesEditorProps, "beforeSave" | "saveBlocked" | "stateScope"> & {
  detail: ConfigDetail;
  sourcePath: string;
  hint: ReactNode;
  errorAction: (close: CloseThen) => ReactNode;
  noLayoutsActions: (close: CloseThen, editRules: () => void) => ReactNode;
};

export function RulesPanel({
  configId,
  suggested,
  configs,
  onClose,
  onSaved,
  saveLabel,
  reviewOf,
  notice,
}: {
  reviewOf?: ReviewOf;
  /** Said beside Save. */
  notice?: RulesEditorProps["notice"];
  /** Else one of the two: a saved config's id, or a suggested draft. */
  configId?: string;
  suggested?: SuggestedDraft;
  configs: { id: string; title: string }[];
  onClose: () => void;
  onSaved: (detail: ConfigDetail) => void;
  /** The Save button's words on a suggested draft. */
  saveLabel?: string;
}) {
  // A Word draft is reviewed by what it reads (#184).
  const reviewable = reviewOf !== undefined || suggested?.detail.source_type === "docx";
  const saveWords = suggested && reviewable ? saveLabel : undefined;
  const confirm = useConfirm();
  const given = reviewOf?.detail ?? suggested?.detail;
  const id = given?.id ?? configId ?? "";
  const detailQuery = useQuery({
    queryKey: ["configs", id],
    queryFn: () => getConfig(id),
    enabled: given === undefined,
  });
  const detail = given ?? detailQuery.data;
  const dirty = useRef(false);
  const onDirtyChange = useCallback((value: boolean) => {
    dirty.current = value;
  }, []);

  const leaves = useRef(0);
  const requestClose = async () => {
    leaves.current += 1;
    if (await closeRulesPanel(dirty.current, detail?.title ?? id, confirm)) onClose();
  };
  const closeThen: CloseThen = (then) => {
    leaves.current += 1;
    void closeRulesPanel(dirty.current, detail?.title ?? id, confirm).then((close) => close && then());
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
        <div className="flex items-center gap-3 max-md:flex-wrap border-b border-[var(--border)] bg-[var(--surface)] px-5 py-3">
          <DialogPrimitive.Title className="text-base font-semibold">
            {reviewOf ? `Review rules: ${reviewOf.detail.title}` : suggested ? "Suggested rules" : "Edit rules"}
          </DialogPrimitive.Title>
          <span className="text-xs text-[var(--ink-faint)] max-md:order-last max-md:basis-full">
            {reviewOf
              ? reviewOf.hint
              : suggested
              ? `Read from your ${suggested?.uploaded ? "files" : "folder"}. Nothing is saved until you click ${saveWords ?? "Save"}.`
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
              folder={reviewOf?.sourcePath ?? suggested?.sourcePath}
              saveLabel={saveWords}
              stateScope={reviewOf?.stateScope}
              saveBlocked={reviewOf?.saveBlocked}
              beforeSave={reviewOf?.beforeSave}
              notice={notice}
              leaveRef={leaves}
              titled={reviewOf !== undefined}
              review={
                reviewable
                  ? ({ draft, setDraft, preview, current, error, retry, saved, editRules }) => (
                      <DraftReview
                        sourcePath={reviewOf?.sourcePath ?? suggested!.sourcePath}
                        uploaded={suggested?.uploaded}
                        schema={detail.json_schema}
                        drafted={detail.data}
                        draft={draft}
                        onChange={setDraft}
                        suggestions={suggested?.suggestions ?? []}
                        unmapped={suggested?.unmapped ?? []}
                        sample={suggested?.sample ?? null}
                        preview={preview}
                        current={current}
                        error={error}
                        onRetry={retry}
                        saved={
                          reviewOf && {
                            layouts: saved?.folder?.layouts,
                            errorAction: reviewOf.errorAction(closeThen),
                            noLayoutsActions: reviewOf.noLayoutsActions(closeThen, editRules),
                          }
                        }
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
