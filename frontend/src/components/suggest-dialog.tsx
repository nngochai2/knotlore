/** The Rules page's "Suggest from a folder" (#153, ADR-0046): asks for the
 * source type and folder, reads it, and hands the suggested draft on to be
 * opened in the side panel. Nothing is saved here. Mounted only while open. */
import * as React from "react";
import { useMutation, useQuery } from "@tanstack/react-query";

import { folderPreviewError, suggestConfig } from "@/api/configs";
import { apiErrorMessage } from "@/api/http";
import { runtimeQuery } from "@/api/runtime";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { instanceNameFor } from "@/lib/ingest-config";
import { sourceLabel, sourcePathHint, sourcePathPlaceholder } from "@/lib/registry";
import { SUGGEST_SOURCES, suggestedDraft, type SuggestedDraft } from "@/lib/suggest";

export function SuggestDialog({
  takenIds,
  onClose,
  onSuggested,
  initial,
}: {
  /** A source's type and folder (#215): filled in and not to be changed, as
   * what is suggested is offered to that source. */
  initial?: { sourceType: string; path: string; uploaded?: { name: string } };
  takenIds: string[];
  onClose: () => void;
  onSuggested: (draft: SuggestedDraft) => void;
}) {
  const [sourceType, setSourceType] = React.useState<string>(initial?.sourceType ?? "obsidian");
  const [typed, setTyped] = React.useState(initial?.path ?? "");
  const path = typed.trim();
  const docker = useQuery(runtimeQuery).data?.docker ?? null;

  const suggest = useMutation({
    mutationFn: () => suggestConfig(sourceType, path),
    onSuccess: (result) =>
      onSuggested(
        suggestedDraft(result, {
          instanceName: initial?.uploaded?.name ?? instanceNameFor({ name: "", sourceType, sourcePath: path }),
          takenIds,
          sourcePath: path,
        }),
      ),
  });
  const problem = suggest.isError
    ? (folderPreviewError(suggest.error)?.message ?? apiErrorMessage(suggest.error))
    : null;

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Suggest rules from a folder</DialogTitle>
          <DialogDescription>
            Knotlore reads a sample of the folder and drafts rules, with what each one is based on. Nothing is saved
            until you review the draft and click Save.
          </DialogDescription>
        </DialogHeader>
        <form
          id="suggest-folder"
          className="space-y-3"
          onSubmit={(e) => {
            e.preventDefault();
            if (path && !suggest.isPending) suggest.mutate();
          }}
        >
          <Select value={sourceType} onValueChange={setSourceType} disabled={initial !== undefined}>
            <SelectTrigger aria-label="Source type">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {SUGGEST_SOURCES.map((type) => (
                <SelectItem key={type} value={type}>
                  {sourceLabel(type)}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          {initial?.uploaded ? (
            // The folder's path is the server's business (#212).
            <p className="text-sm text-[var(--ink-muted)]">This source's uploaded files.</p>
          ) : (
            <div>
              <Input
                autoFocus
                readOnly={initial !== undefined}
                aria-label="Folder path"
                className="font-mono"
                placeholder={sourcePathPlaceholder(sourceType, docker)}
                value={typed}
                onChange={(e) => setTyped(e.target.value)}
              />
              <p className="mt-1 text-xs text-[var(--ink-muted)]">{sourcePathHint(sourceType, docker)}</p>
            </div>
          )}
          {problem && (
            <p role="alert" className="rounded-md bg-[var(--fail-soft)] p-2.5 text-sm text-[var(--fail)]">
              {problem}
            </p>
          )}
        </form>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" form="suggest-folder" disabled={!path || suggest.isPending}>
            {suggest.isPending ? "Reading your folder…" : "Suggest rules"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
