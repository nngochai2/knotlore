/** Picking Word files for an upload source: the drop zone, one question about
 * names already in use, and the batch's progress (#212). A source's page and
 * Add source (#213) share it. */
import * as React from "react";
import { useQuery } from "@tanstack/react-query";

import { apiErrorMessage } from "@/api/http";
import { getUploadLimits, uploads } from "@/api/uploads";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { UploadDropZone } from "@/components/upload-drop-zone";
import { UploadReport } from "@/components/upload-report";
import { sizeText, sortPicked, type Clash, type Refused } from "@/lib/uploads";

// `retried` are the failures being tried again, dropped once the answer is in.
type Pending = { send: File[]; clashing: Clash[]; refused: Refused[]; retried: number[] };

/** Where the report of a pick goes before there is a source to hold it. */
export const NO_SOURCE_YET = "new";

export function FileAdder({
  instanceId,
  ensureSource,
  currentNames,
}: {
  /** Null until the first file is sent, where Add source makes the source. */
  instanceId: string | null;
  ensureSource: () => Promise<string>;
  /** The names in the source as it is now, not as it was when the page opened. */
  currentNames: () => Promise<string[]>;
}) {
  const key = instanceId ?? NO_SOURCE_YET;
  const items = React.useSyncExternalStore(uploads.subscribe, () => uploads.items(key), () => uploads.items(key));
  const limits = useQuery({ queryKey: ["uploadLimits"], queryFn: getUploadLimits, staleTime: Infinity });
  const [pending, setPending] = React.useState<Pending | null>(null);
  const [tooMany, setTooMany] = React.useState(0);
  const [problem, setProblem] = React.useState<string | null>(null);

  async function send(files: File[], replace: File[], refused: Refused[], skipped: string[], retried: number[] = []) {
    const batch = [...files.map((file) => ({ file, replace: false })), ...replace.map((file) => ({ file, replace: true }))];
    uploads.drop(key, retried);
    // Nothing worth making a source for: only say what was refused.
    if (batch.length === 0) return uploads.add(key, batch, refused, skipped);
    try {
      const id = await ensureSource();
      if (id !== key) uploads.clear(key);
      uploads.add(id, batch, refused, skipped);
    } catch (error) {
      setProblem(apiErrorMessage(error));
    }
  }

  async function picked(files: File[], folders: string[], retried: number[] = []) {
    if (files.length + folders.length === 0 || !limits.data) return;
    setProblem(null);
    const names = await currentNames().catch(() => []);
    const sorted = sortPicked(files, limits.data, names, folders, uploads.sending(key));
    setTooMany(sorted.tooMany);
    if (sorted.clashing.length > 0) setPending({ ...sorted, retried });
    else if (!sorted.tooMany) await send(sorted.send, [], sorted.refused, [], retried);
  }

  const answer = (replace: boolean) => {
    if (!pending) return;
    const clashing = pending.clashing;
    void send(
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
    if (pending && pending.refused.length > 0) void send([], [], pending.refused, []);
    setPending(null);
  };

  /** As if picked again, so that a replace is asked about again. */
  const tryAgain = () => {
    const again = uploads.retryable(key);
    void picked(again.map((a) => a.file), [], again.map((a) => a.id));
  };

  const count = pending?.clashing.length ?? 0;
  return (
    <>
      {limits.isError && (
        <p role="alert" className="rounded-md bg-[var(--fail-soft)] p-2.5 text-sm text-[var(--fail)]">
          Couldn't check the upload limits, so files can't be added just now.{" "}
          <button type="button" className="cursor-pointer underline" onClick={() => void limits.refetch()}>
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
        <p role="alert" className="rounded-md bg-[var(--fail-soft)] p-2.5 text-sm text-[var(--fail)]">
          You picked {tooMany} files. Pick at most {limits.data?.max_files} at a time; none were sent.
        </p>
      )}
      {problem && (
        <p role="alert" className="rounded-md bg-[var(--fail-soft)] p-2.5 text-sm text-[var(--fail)]">
          {problem}
        </p>
      )}
      <UploadReport items={items} onClose={() => uploads.clear(key)} onRetry={tryAgain} />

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
    </>
  );
}
