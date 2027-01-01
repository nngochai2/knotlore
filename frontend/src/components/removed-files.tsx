/** The removed and replaced files of an upload source, and what happened to
 * its files (#212). */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { apiErrorMessage } from "@/api/http";
import { getUploadState, listRemovedFiles, restoreFile, type RemovedFile } from "@/api/uploads";
import { useConfirm } from "@/components/confirm-dialog";
import { Button } from "@/components/ui/button";
import { toast } from "@/hooks/use-toast";

const day = (time: string) => new Date(time).toLocaleDateString();

export function RemovedFileRow({ file, onRestore, busy }: { file: RemovedFile; onRestore: () => void; busy: boolean }) {
  return (
    <li className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-[var(--border)] px-4 py-2.5 text-sm [overflow-wrap:anywhere]">
      <div className="min-w-0">
        <div className="font-semibold text-[var(--ink)]">{file.name}</div>
        <div className="text-xs text-[var(--ink-muted)]">
          {file.why === "replaced" ? "Replaced" : "Removed"} {day(file.removed_at)} · deleted for good on {day(file.expires_at)}
        </div>
        {file.still_in_graph && (
          <div className="text-xs text-[var(--warn)]">Its requirements are still in the graph until a run succeeds.</div>
        )}
      </div>
      <Button size="sm" variant="outline" disabled={busy} onClick={onRestore} aria-label={`Restore ${file.name}`}>
        Restore
      </Button>
    </li>
  );
}

export function RemovedFiles({ instanceId, runs }: { instanceId: string; runs: string }) {
  const client = useQueryClient();
  const confirm = useConfirm();
  const removed = useQuery({
    queryKey: ["removedFiles", instanceId, runs],
    queryFn: () => listRemovedFiles(instanceId),
  });
  const state = useQuery({ queryKey: ["uploadState", instanceId, runs], queryFn: () => getUploadState(instanceId) });

  const restore = useMutation({
    mutationFn: ({ file, replace }: { file: RemovedFile; replace: boolean }) => restoreFile(instanceId, file.file_id, replace),
    onSuccess: (_, { file }) => {
      toast({ title: `Restored ${file.name}` });
      // Its row goes, and the focus with it.
      document.getElementById("document-search")?.focus();
    },
    onError: (error) => toast({ variant: "destructive", title: "Couldn't restore", description: apiErrorMessage(error) }),
    onSettled: () => {
      for (const key of ["uploadState", "documents", "removedFiles", "instance"]) {
        void client.invalidateQueries({ queryKey: [key, instanceId] });
      }
    },
  });

  async function onRestore(file: RemovedFile) {
    if (file.name_in_use) {
      const go = await confirm({
        title: `Replace the current ${file.name}?`,
        description: "A file with this name is in the source. It moves to Removed files, and this one takes its place.",
        confirmLabel: "Replace and restore",
        destructive: false,
      });
      if (!go) return;
    }
    restore.mutate({ file, replace: file.name_in_use });
  }

  const files = removed.data?.files ?? [];
  const log = state.data?.log ?? [];
  if (files.length === 0 && log.length === 0 && !removed.isError) return null;
  return (
    <div className="mt-6 flex flex-col gap-3">
      {removed.isError && (
        <p className="text-sm text-[var(--fail)]">
          Couldn't load the removed files.{" "}
          <button type="button" className="cursor-pointer underline" onClick={() => void removed.refetch()}>
            Retry
          </button>
        </p>
      )}
      {files.length > 0 && (
        <details>
          <summary className="cursor-pointer text-sm font-semibold text-[var(--ink)]">Removed files ({files.length})</summary>
          <ul className="mt-2 flex flex-col gap-2">
            {files.map((file) => (
              <RemovedFileRow key={file.file_id} file={file} busy={restore.isPending} onRestore={() => void onRestore(file)} />
            ))}
          </ul>
        </details>
      )}
      {log.length > 0 && (
        <details>
          <summary className="cursor-pointer text-sm font-semibold text-[var(--ink)]">History of uploads and removals</summary>
          <p className="mt-2 text-xs text-[var(--ink-muted)]">
            The server records each change with the address it came from. That isn't proof of who did it.
          </p>
          <ul className="mt-1 text-xs text-[var(--ink-muted)] [overflow-wrap:anywhere]">
            {log.map((entry, i) => (
              <li key={i}>
                {new Date(entry.time).toLocaleString()} · {entry.action} · {entry.name}
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}
