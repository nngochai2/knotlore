/** Adding files to an upload source (#212): what to know first, the drop zone,
 * one question about names already in use, and the batch's progress. */
import * as React from "react";
import { Link } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";

import { getUploadLimits, getUploadState, uploads, type UploadState } from "@/api/uploads";
import type { Instance } from "@/api/instances";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { UploadDropZone } from "@/components/upload-drop-zone";
import { UploadReport } from "@/components/upload-report";
import { sizeText, sortPicked, summary, throttled, type Clash, type Refused } from "@/lib/uploads";

// `retried` are the failures being tried again, dropped once the answer is in.
type Pending = { send: File[]; clashing: Clash[]; refused: Refused[]; retried: number[] };

const NOTE = "rounded-md p-2.5 text-sm";

/** What the next upload will lead to. */
export function UploadNotes({
  state,
  instanceId,
  running = false,
}: {
  state: UploadState;
  instanceId: string;
  /** The page says so itself while a run is going. */
  running?: boolean;
}) {
  const choose = (
    <Link to={`/ingest?instance_id=${instanceId}`} className="underline">
      Choose the rules and run it
    </Link>
  );
  if (state.rules === "none")
    return (
      <p className={`${NOTE} bg-[var(--warn-soft)] text-[var(--warn)]`}>
        Uploaded files are stored, but nothing reads them until someone chooses this source's rules. {choose}
        {" once; later uploads are then read straight away."}
      </p>
    );
  if (state.rules === "missing")
    return (
      <p className={`${NOTE} bg-[var(--warn-soft)] text-[var(--warn)]`}>
        The rules of the last run are gone, so uploaded files are stored but not read. {choose}.
      </p>
    );
  return (
    <>
      {state.rules_changed && (
        <p className={`${NOTE} bg-[var(--warn-soft)] text-[var(--warn)]`}>
          The rules, or the way Word files are read, have changed since the last run. Uploading reads the older
          documents again too, and they may lose requirements.
        </p>
      )}
      {state.unread && !running && (
        <p role="status" className={`${NOTE} bg-[var(--surface-2)] text-[var(--ink-muted)]`}>
          Saved changes are waiting to be read. A run starts by itself; the list below updates as it does.
        </p>
      )}
    </>
  );
}

export function UploadPanel({ instance, runs }: { instance: Instance; runs: string }) {
  const client = useQueryClient();
  const items = React.useSyncExternalStore(uploads.subscribe, () => uploads.items(instance.id), () => uploads.items(instance.id));
  const limits = useQuery({ queryKey: ["uploadLimits"], queryFn: getUploadLimits, staleTime: Infinity });
  const state = useQuery({
    queryKey: ["uploadState", instance.id, runs],
    queryFn: () => getUploadState(instance.id),
    refetchInterval: (query) => (query.state.data?.unread && query.state.data.rules === "ok" ? 2000 : false),
  });
  const [pending, setPending] = React.useState<Pending | null>(null);
  const [tooMany, setTooMany] = React.useState(0);

  // Once in a while, not for every one of 200 files.
  const refresh = React.useMemo(() => throttled(() => {
    for (const key of ["uploadState", "documents", "removedFiles"]) {
      void client.invalidateQueries({ queryKey: [key, instance.id] });
    }
    void client.invalidateQueries({ queryKey: ["instance", instance.id] });
  }, 1500), [client, instance.id]);

  // Each saved file, and each look while a run is awaited: the page hears of
  // the run this way well before its own slow refresh.
  const saved = summary(items).saved;
  React.useEffect(() => {
    if (saved > 0) refresh();
  }, [saved, refresh]);
  React.useEffect(() => {
    if (state.dataUpdatedAt) void client.invalidateQueries({ queryKey: ["instance", instance.id] });
  }, [state.dataUpdatedAt, client, instance.id]);

  function send(files: File[], replace: File[], refused: Refused[], skipped: string[], retried: number[] = []) {
    uploads.drop(instance.id, retried);
    uploads.add(
      instance.id,
      [...files.map((file) => ({ file, replace: false })), ...replace.map((file) => ({ file, replace: true }))],
      refused,
      skipped,
    );
  }

  async function picked(files: File[], folders: string[], retried: number[] = []) {
    if (files.length + folders.length === 0 || !limits.data) return;
    // As the source is now, not as it was when the page opened.
    const { data } = await state.refetch();
    const sorted = sortPicked(files, limits.data, data?.names ?? [], folders, uploads.sending(instance.id));
    setTooMany(sorted.tooMany);
    if (sorted.clashing.length > 0) setPending({ ...sorted, retried });
    else if (!sorted.tooMany) send(sorted.send, [], sorted.refused, [], retried);
  }

  const answer = (replace: boolean) => {
    if (!pending) return;
    const clashing = pending.clashing;
    send(
      pending.send,
      replace ? clashing.map((c) => c.file) : [],
      pending.refused,
      replace ? [] : clashing.map((c) => c.file.name),
      pending.retried,
    );
    setPending(null);
  };

  /** Nothing goes, but what was refused is still said. Failures stay to be tried. */
  const cancel = () => {
    if (pending && pending.refused.length > 0) send([], [], pending.refused, []);
    setPending(null);
  };

  /** As if picked again, so that a replace is asked about again. */
  const tryAgain = () => {
    const again = uploads.retryable(instance.id);
    void picked(again.map((a) => a.file), [], again.map((a) => a.id));
  };

  const count = pending?.clashing.length ?? 0;
  return (
    <div className="mb-4 flex flex-col gap-2.5">
      {state.data && (
        <UploadNotes
          state={state.data}
          instanceId={instance.id}
          running={instance.last_status === "pending" || instance.last_status === "running"}
        />
      )}
      {(state.isError || limits.isError) && (
        <p role="alert" className={`${NOTE} bg-[var(--fail-soft)] text-[var(--fail)]`}>
          Couldn't check this source, so files can't be added just now.{" "}
          <button
            type="button"
            className="cursor-pointer underline"
            onClick={() => void Promise.all([state.refetch(), limits.refetch()])}
          >
            Retry
          </button>
        </p>
      )}
      {limits.data && (
        <UploadDropZone
          onFiles={(files, folders) => void picked(files, folders)}
          hint={`Up to ${limits.data.max_files} files at once, ${sizeText(limits.data.max_file_bytes)} each. Anyone who can open Knotlore can add, replace and remove them.`}
        />
      )}
      {tooMany > 0 && (
        <p role="alert" className={`${NOTE} bg-[var(--fail-soft)] text-[var(--fail)]`}>
          You picked {tooMany} files. Pick at most {limits.data?.max_files} at a time; none were sent.
        </p>
      )}
      <UploadReport
        items={items}
        onClose={() => uploads.clear(instance.id)}
        onRetry={tryAgain}
      />

      <Dialog open={pending !== null} onOpenChange={(open) => !open && cancel()}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{count === 1 ? "A file has this name already" : `${count} files have these names already`}</DialogTitle>
            <DialogDescription>
              Replacing keeps the current {count === 1 ? "version" : "versions"} for 30 days, under Removed files.
            </DialogDescription>
          </DialogHeader>
          <ul className="max-h-56 overflow-y-auto text-sm [overflow-wrap:anywhere]">
            {pending?.clashing.map((clash) => <li key={clash.existing}>{clash.existing}</li>)}
          </ul>
          <DialogFooter>
            <Button variant="outline" onClick={cancel}>
              Cancel
            </Button>
            <Button variant="outline" onClick={() => answer(false)}>
              {`Skip ${count === 1 ? "it" : "these"}${pending?.send.length ? ", upload the rest" : ""}`}
            </Button>
            <Button onClick={() => answer(true)}>{count === 1 ? "Replace it" : `Replace all ${count}`}</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
