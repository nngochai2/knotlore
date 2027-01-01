/** The upload source Add source is filling (#213): made at the first file,
 * carried on with if it was left unrun, and gone if someone removed it.
 *
 * What the user chose is page state (ADR-0045), so it is there again after
 * leaving during an upload; the uploads themselves live outside the page. */
import * as React from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";

import { ApiError } from "@/api/http";
import { createInstance, getInstance, goneMessage, listDocuments, type Instance } from "@/api/instances";
import { getUploadState, uploads } from "@/api/uploads";
import { NO_SOURCE_YET } from "@/components/file-adder";
import { usePageRef, usePageState } from "@/hooks/use-page-state";
import { isUnfinished, waitingFor, type Place } from "@/lib/add-source";
import { summary, throttled } from "@/lib/uploads";

export function useAddSource({
  draft,
  isExisting,
  selectedInstanceId,
  selectedInstance,
}: {
  draft: { name: string; sourceType: string; sourcePath: string; sinks: string[] };
  isExisting: boolean;
  selectedInstanceId: string;
  selectedInstance: Instance | undefined;
}) {
  const client = useQueryClient();
  const [chosenPlace, setPlace] = usePageState<Place | null>("ingest.place", null);
  // A link that brings a folder's path means that folder.
  const place: Place = chosenPlace ?? (draft.sourcePath ? "folder" : "upload");
  const [newId, setNewId] = usePageState<string | null>("ingest.uploadId", null);
  // Kept, so a source removed while it is open is still known to have been one.
  const [resumed, setResumed] = usePageState<string | null>("ingest.resumedUpload", null);
  React.useEffect(() => {
    if (isExisting && selectedInstance?.uploads) setResumed(selectedInstance.id);
  }, [isExisting, selectedInstance, setResumed]);

  const uploading = isExisting
    ? !!selectedInstance?.uploads || (!selectedInstance && resumed === selectedInstanceId && resumed !== null)
    : draft.sourceType === "docx" && place === "upload";
  const id = !uploading ? null : isExisting ? selectedInstanceId : newId;

  const sourceQuery = useQuery({
    queryKey: ["instance", id],
    queryFn: () => getInstance(id!),
    enabled: id !== null,
    retry: (count, error) => !(error instanceof ApiError && error.status === 404) && count < 3,
    refetchInterval: 15000,
  });
  const gone = goneMessage(sourceQuery.error);
  const source = gone ? undefined : (sourceQuery.data ?? (id === selectedInstanceId ? selectedInstance : undefined));
  // Nothing made yet counts: it is what Add source is about to make.
  const unfinished = uploading && (source ? isUnfinished(source) : !isExisting);

  const key = id ?? NO_SOURCE_YET;
  const items = React.useSyncExternalStore(uploads.subscribe, () => uploads.items(key), () => uploads.items(key));
  const saved = summary(items).saved;
  const waiting = uploading ? waitingFor(items) : null;

  // Until it runs, what is in it can change with nothing here to say so: a
  // file checked after Stop, or one added from another window.
  const again = unfinished ? 4000 : false;
  const stateQuery = useQuery({
    queryKey: ["uploadState", id, "wizard"],
    queryFn: () => getUploadState(id!),
    enabled: id !== null && !gone,
    refetchInterval: again,
  });
  const filesQuery = useQuery({
    queryKey: ["documents", id, "wizard"],
    queryFn: () => listDocuments(id!, { q: "", state: "all", offset: 0 }),
    enabled: id !== null && !gone,
    refetchInterval: again,
  });

  const refresh = React.useMemo(
    () =>
      throttled(() => {
        for (const name of ["uploadState", "documents", "instance"]) {
          void client.invalidateQueries({ queryKey: [name, id] });
        }
      }, 1500),
    [client, id],
  );
  React.useEffect(() => {
    if (saved > 0) refresh();
  }, [saved, refresh]);

  // Rules tried on the files before these ones say nothing about them now.
  const files = stateQuery.data?.names.join("\n");
  const path = source?.source_path;
  React.useEffect(() => {
    if (path === undefined || files === undefined) return;
    void client.invalidateQueries({
      predicate: (query) => query.queryKey[2] === "folder-preview" && query.queryKey[3] === path,
    });
  }, [client, path, files, saved]);

  // One source, however many files are picked while it is being made.
  const making = usePageRef<Promise<string> | null>("ingest.makingUpload", null);
  function ensureSource(): Promise<string> {
    if (id) return Promise.resolve(id);
    if (making.current) return making.current;
    const made: Promise<string> = createInstance({
      // Left out, the server picks one no other source has.
      name: draft.name.trim() || undefined,
      source_type: "docx",
      sinks: draft.sinks,
      uploads: true,
      remove_if_unrun: true,
    })
      .then(({ instance_id }) => {
        if (making.current === made) setNewId(instance_id);
        void client.invalidateQueries({ queryKey: ["instances"] });
        return instance_id;
      })
      .catch((error: unknown) => {
        if (making.current === made) making.current = null;
        throw error;
      });
    making.current = made;
    return made;
  }

  /** Forgets the source here. Its uploads carry on: only Stop and Discard
   * stop them. */
  function forget() {
    // One still being made is no longer the wizard's.
    making.current = null;
    setNewId(null);
    setResumed(null);
    setPlace(null);
  }

  return {
    place,
    setPlace,
    uploading,
    unfinished,
    id,
    newId,
    source,
    gone,
    waiting,
    ensureSource,
    currentNames: async () => (id ? ((await stateQuery.refetch()).data?.names ?? []) : []),
    removesAt: unfinished ? (stateQuery.data?.removes_at ?? null) : null,
    documents: filesQuery.data?.documents ?? [],
    fileCount: gone ? 0 : (filesQuery.data?.counts.all ?? 0),
    stop: () => {
      uploads.stop(key);
      refresh();
    },
    forget,
  };
}

export type AddSource = ReturnType<typeof useAddSource>;
