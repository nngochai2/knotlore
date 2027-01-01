/** Step 3's files, for a Word source whose documents are uploaded (#213). */
import { useMutation, useQueryClient } from "@tanstack/react-query";

import { apiErrorMessage } from "@/api/http";
import { deleteInstance, renameInstance } from "@/api/instances";
import { removeFile } from "@/api/uploads";
import { useConfirm } from "@/components/confirm-dialog";
import { FileAdder } from "@/components/file-adder";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import type { AddSource } from "@/hooks/use-add-source";
import { toast } from "@/hooks/use-toast";
import { removalNote } from "@/lib/add-source";
import { plural } from "@/lib/utils";

/** What whoever had a removed source open is told, in the server's words. */
export function GoneNotice({ message, onStartOver }: { message: string; onStartOver: () => void }) {
  return (
    <div role="alert" className="rounded-md bg-[var(--warn-soft)] p-3 text-sm text-[var(--warn)]">
      <p>{message}</p>
      <Button size="sm" variant="outline" className="mt-2" onClick={onStartOver}>
        Start over
      </Button>
    </div>
  );
}

export function UploadStep({
  add,
  name,
  onName,
  named,
}: {
  add: AddSource;
  name: string;
  onName: (name: string) => void;
  /** A source carried on with has its name; only a new one is asked for it. */
  named: boolean;
}) {
  const client = useQueryClient();
  const confirm = useConfirm();
  const refresh = () => {
    for (const key of ["uploadState", "documents", "instance"]) {
      void client.invalidateQueries({ queryKey: [key, add.id] });
    }
  };
  const remove = useMutation({
    mutationFn: (fileId: string) => removeFile(add.id!, fileId),
    onError: (error) => toast({ variant: "destructive", title: "Couldn't remove", description: apiErrorMessage(error) }),
    onSettled: refresh,
  });
  const rename = useMutation({
    mutationFn: (to: string) => renameInstance(add.id!, to),
    onSettled: () => {
      refresh();
      void client.invalidateQueries({ queryKey: ["instances"] });
    },
  });
  const discard = useMutation({
    mutationFn: () => deleteInstance(add.id!),
    onSuccess: () => {
      add.forget();
      void client.invalidateQueries({ queryKey: ["instances"] });
    },
    onError: (error) => toast({ variant: "destructive", title: "Couldn't discard", description: apiErrorMessage(error) }),
  });
  async function askToDiscard() {
    const go = await confirm({
      title: "Discard this source?",
      description:
        "The source goes, and its files with it. Whoever runs the server can recover them for 30 days.",
      confirmLabel: "Discard",
    });
    if (go) discard.mutate();
  }

  const more = add.fileCount - add.documents.length;
  return (
    <div className="space-y-3">
      {!named && (
        <div className="max-w-md">
          <Label htmlFor="instance-name">Name (optional)</Label>
          <Input
            id="instance-name"
            value={name}
            onChange={(e) => onName(e.target.value)}
            onBlur={() => {
              const to = name.trim();
              if (add.source && to && to !== add.source.name) rename.mutate(to);
            }}
            placeholder="Uploaded documents"
          />
        </div>
      )}
      <FileAdder instanceId={add.id} ensureSource={add.ensureSource} currentNames={add.currentNames} />
      {add.waiting && (
        <div className="flex flex-wrap items-center gap-2 text-sm text-[var(--ink-muted)]">
          <span role="status">{add.waiting} The rules come after.</span>
          <Button size="sm" variant="outline" onClick={add.stop}>
            Stop and continue without them
          </Button>
        </div>
      )}
      {add.fileCount > 0 && (
        <div>
          <h3 className="mb-1.5 text-sm font-medium text-[var(--ink)]">{plural(add.fileCount, "file")}</h3>
          <ul className="max-h-48 overflow-y-auto rounded-lg border border-[var(--border)] text-sm [overflow-wrap:anywhere]">
            {add.documents.map((document) => (
              <li
                key={document.doc_id}
                className="flex items-baseline justify-between gap-3 border-b border-[var(--border)] px-3 py-1.5 last:border-b-0"
              >
                <span>{document.label}</span>
                {document.file_id && (
                  <button
                    type="button"
                    className="shrink-0 cursor-pointer text-xs text-[var(--fail)] underline"
                    aria-label={`Remove ${document.label}`}
                    onClick={() => remove.mutate(document.file_id!)}
                  >
                    Remove
                  </button>
                )}
              </li>
            ))}
          </ul>
          {more > 0 && <p className="mt-1 text-xs text-[var(--ink-muted)]">And {more} more.</p>}
        </div>
      )}
      {add.id && (add.removesAt || add.unfinished) && (
        <p className="flex flex-wrap items-baseline gap-x-3 text-xs text-[var(--ink-muted)]">
          {add.removesAt && <span>{removalNote(add.removesAt)}</span>}
          <button type="button" className="cursor-pointer underline" onClick={() => void askToDiscard()}>
            Discard it
          </button>
        </p>
      )}
    </div>
  );
}
