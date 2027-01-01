/** Adding files to an upload source on its page (#212): what to know first,
 * then the files. */
import * as React from "react";
import { Link } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";

import { getUploadState, uploads, type UploadState } from "@/api/uploads";
import type { Instance } from "@/api/instances";
import { FileAdder } from "@/components/file-adder";
import { removalNote } from "@/lib/add-source";
import { summary, throttled } from "@/lib/uploads";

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
      <>
        <p className={`${NOTE} bg-[var(--warn-soft)] text-[var(--warn)]`}>
          Uploaded files are stored, but nothing reads them until someone chooses this source's rules. {choose}
          {" once; later uploads are then read straight away."}
        </p>
        {state.removes_at && (
          <p className={`${NOTE} bg-[var(--surface-2)] text-[var(--ink-muted)]`}>{removalNote(state.removes_at)}</p>
        )}
      </>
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
  const state = useQuery({
    queryKey: ["uploadState", instance.id, runs],
    queryFn: () => getUploadState(instance.id),
    refetchInterval: (query) => (query.state.data?.unread && query.state.data.rules === "ok" ? 2000 : false),
  });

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

  return (
    <div className="mb-4 flex flex-col gap-2.5">
      {state.data && (
        <UploadNotes
          state={state.data}
          instanceId={instance.id}
          running={instance.last_status === "pending" || instance.last_status === "running"}
        />
      )}
      {state.isError && (
        <p role="alert" className={`${NOTE} bg-[var(--fail-soft)] text-[var(--fail)]`}>
          Couldn't check this source.{" "}
          <button type="button" className="cursor-pointer underline" onClick={() => void state.refetch()}>
            Retry
          </button>
        </p>
      )}
      <FileAdder
        instanceId={instance.id}
        ensureSource={async () => instance.id}
        currentNames={async () => (await state.refetch()).data?.names ?? []}
      />
    </div>
  );
}
