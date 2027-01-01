/** "Review rules" on a Word source's page (#215): the rules of its last run,
 * reviewed on its own folder, and saved only by Save. */
import { useEffect, useState, type ReactNode } from "react";
import { useNavigate } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { getConfig, listConfigs, previewNewConfig, type ConfigData, type ConfigDetail } from "@/api/configs";
import { ApiError, apiErrorMessage } from "@/api/http";
import { getInstance, listInstances, type Instance } from "@/api/instances";
import { createJob } from "@/api/jobs";
import { useConfirm } from "@/components/confirm-dialog";
import { RulesPanel } from "@/components/rules-panel";
import { SuggestDialog } from "@/components/suggest-dialog";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { toast } from "@/hooks/use-toast";
import { requirementTotal } from "@/lib/review";
import { forgetEditor, startGuided } from "@/lib/rules-page";
import { sameConfig } from "@/lib/config-settings";
import {
  guardRemoval,
  guardSave,
  listNames,
  runNotice,
  saveWarning,
  sharedBy,
  sharingSources,
} from "@/lib/source-review";
import type { PreviewResult } from "@/lib/preview-graph";
import type { SuggestedDraft } from "@/lib/suggest";
import { cn } from "@/lib/utils";

/** Where focus goes when the review closes. */
export const REVIEW_BUTTON = "review-rules";

const totalOf = (result: PreviewResult | null) => (result?.folder ? requirementTotal(result.folder.layouts) : null);

export function SourceReview({
  instance,
  onClose,
  onChangeFolder,
}: {
  instance: Instance;
  onClose: () => void;
  onChangeFolder: () => void;
}) {
  const confirm = useConfirm();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  // The rules of the run that was last when this opened.
  const [configId] = useState(instance.last_config_id);
  const [scope] = useState(() => {
    const scope = `rules:source:${instance.id}`;
    forgetEditor(scope);
    return scope;
  });
  // Read once for each opening: what Save compares with.
  const detailQuery = useQuery({
    queryKey: ["configs", configId, "review", instance.id],
    queryFn: () => getConfig(configId!),
    enabled: configId !== null,
    staleTime: Infinity,
    gcTime: 0,
    retry: (count, error) => !(error instanceof ApiError && error.status === 404) && count < 3,
  });
  const sourcesQuery = useQuery({ queryKey: ["instances"], queryFn: listInstances, refetchOnMount: "always" });
  const configsQuery = useQuery({ queryKey: ["configs"], queryFn: listConfigs });
  const shared =
    sourcesQuery.isFetchedAfterMount && !sourcesQuery.isError && configId !== null
      ? sharingSources(sourcesQuery.data!.instances, instance, configId)
      : null;
  const [deleted, setDeleted] = useState(false);
  // Saved, and asking about a run: the panel is gone meanwhile.
  const [written, setWritten] = useState(false);
  const run = useMutation({
    mutationFn: (rules: string) => createJob({ instance_id: instance.id, config_id: rules }),
    onSuccess: () =>
      Promise.all([
        queryClient.invalidateQueries({ queryKey: ["instance", instance.id] }),
        queryClient.invalidateQueries({ queryKey: ["instances"] }),
      ]),
  });
  // New rules from this folder, for rules the review can't correct.
  const [asking, setAsking] = useState(false);
  const [suggested, setSuggested] = useState<SuggestedDraft | null>(null);

  // The review replaces one dialog with another, so none of them knows what
  // opened the first: focus goes back to the button, unless a dialog is next.
  useEffect(
    () => () => {
      setTimeout(() => {
        if (!document.querySelector('[role="dialog"]')) document.getElementById(REVIEW_BUTTON)?.focus();
      }, 250);
    },
    [],
  );

  /** After a save: this source's next run, now if the user likes. */
  const offerRun = async (detail: ConfigDetail, others: string[], replaced: boolean) => {
    setWritten(true);
    const later = replaced
      ? `This source keeps its old rules until it is run with ${detail.title}.`
      : "The saved rules are used from the next run.";
    try {
      const { last_status } = await queryClient.fetchQuery({
        queryKey: ["instance", instance.id],
        queryFn: () => getInstance(instance.id),
        staleTime: 0,
      });
      if (last_status === "pending" || last_status === "running") {
        toast({ title: "A run is under way", description: later });
      } else if (
        await confirm({
          title: "Run now?",
          description: runNotice(others),
          confirmLabel: "Run now",
          cancelLabel: "Not now",
          destructive: false,
        })
      ) {
        await run.mutateAsync(detail.id);
        navigate("?tab=runs", { replace: true });
        return;
      } else if (replaced) {
        toast({ title: "Not run", description: later });
      }
    } catch (error) {
      toast({ variant: "destructive", title: "Couldn't start the run", description: apiErrorMessage(error) });
    }
    onClose();
  };

  if (written) return null;

  if (asking) {
    return (
      <SuggestDialog
        takenIds={(configsQuery.data?.configs ?? []).map((c) => c.id)}
        initial={{
          sourceType: instance.source_type,
          path: instance.source_path,
          uploaded: instance.uploads ? { name: instance.name } : undefined,
        }}
        onClose={onClose}
        onSuggested={(draft) => {
          startGuided(draft.detail.id, true);
          setAsking(false);
          setSuggested(draft);
        }}
      />
    );
  }
  if (suggested) {
    return (
      <RulesPanel
        suggested={suggested}
        configs={configsQuery.data?.configs ?? []}
        onClose={onClose}
        onSaved={(detail) => void offerRun(detail, [], true)}
        notice={() => (
          <p className="m-0 text-xs text-[var(--ink-muted)]">
            Save makes new rules. A run of this source with them removes requirements they don&apos;t read.
          </p>
        )}
      />
    );
  }

  const runAgain = (
    <Button onClick={() => navigate(`/ingest?instance_id=${instance.id}`)}>Run again</Button>
  );
  if (configId === null) {
    return (
      <DeadEnd title="This source hasn't run yet" onClose={onClose} action={runAgain}>
        There are no rules to review until it has. Run it, choosing the rules to read it with.
      </DeadEnd>
    );
  }
  const detail = detailQuery.data;
  if (!detail) {
    if (detailQuery.error instanceof ApiError && detailQuery.error.status === 404) {
      return (
        <DeadEnd title="The rules of the last run are gone" onClose={onClose} action={runAgain}>
          There is no rule config called {configId} any more. Run the source again with other rules.
        </DeadEnd>
      );
    }
    return (
      <DeadEnd
        title="Review rules"
        onClose={onClose}
        action={detailQuery.isError && <Button onClick={() => void detailQuery.refetch()}>Retry</Button>}
      >
        {detailQuery.isError ? `Couldn't load the rules: ${apiErrorMessage(detailQuery.error)}` : "Loading…"}
      </DeadEnd>
    );
  }

  return (
    <RulesPanel
      configs={configsQuery.data?.configs ?? []}
      onClose={onClose}
      onSaved={(written) => void offerRun(written, shared ?? [], false)}
      reviewOf={{
        detail,
        sourcePath: instance.source_path,
        stateScope: scope,
        hint: <Hint status={instance.last_status} uploaded={instance.uploads} />,
        saveBlocked: shared === null,
        beforeSave: async (data, counted, abandoned, counting) => {
          // Never over the question about leaving, or after it.
          const ask = async (question: { title: string; description: string }) =>
            !abandoned() &&
            (await confirm({ ...question, confirmLabel: "Save anyway", cancelLabel: "Keep reviewing" }));
          const count = async (rules: ConfigData) => {
            const result = await previewNewConfig("docx", rules, instance.source_path, null);
            return requirementTotal(result.folder?.layouts);
          };
          const go = await guardRemoval(
            { saved: totalOf(counted.saved), now: counted.current ? totalOf(counted.preview) : null },
            { saved: () => count(detail.data), now: () => count(data) },
            ask,
            counting,
          );
          if (!go) return false;
          const outcome = await guardSave(
            detail.data,
            async () => (await getConfig(detail.id)).data,
            () =>
              ask({
                title: "These rules were changed",
                description: "They were changed while you were reviewing. Save anyway and replace that change?",
              }),
          );
          if (outcome === "deleted") setDeleted(true);
          return outcome === "save";
        },
        errorAction: (close) =>
          instance.uploads ? null : (
            <button type="button" className="ml-2 cursor-pointer underline" onClick={() => close(onChangeFolder)}>
              Change folder
            </button>
          ),
        noLayoutsActions: (close, editRules) => (
          <>
            <Button size="sm" onClick={() => close(() => setAsking(true))}>
              Suggest rules from this folder
            </Button>
            <Button size="sm" variant="outline" onClick={editRules}>
              Edit rules
            </Button>
          </>
        ),
      }}
      notice={({ preview, saved: before, current, draft, uncounted }) => {
        const warning = sameConfig(draft, detail.data)
          ? null
          : saveWarning(totalOf(before), current ? totalOf(preview) : null, uncounted);
        return (
          <div className="text-xs [overflow-wrap:anywhere] text-[var(--ink-muted)]">
            {warning && (
              <p className={cn("m-0", (warning.fewer || warning.strong) && "font-semibold text-[var(--warn)]")}>
                <span className="max-md:hidden">{warning.text}</span>
                <span className="md:hidden">{warning.short}</span>
              </p>
            )}
            {shared !== null && shared.length > 0 && <SharedBy names={shared} />}
            {sourcesQuery.isError && (
              <p role="alert" className="m-0 mt-0.5 text-[var(--fail)]">
                Couldn&apos;t check which other sources use these rules, so they can&apos;t be saved yet.{" "}
                <button type="button" className="cursor-pointer underline" onClick={() => void sourcesQuery.refetch()}>
                  Retry
                </button>
              </p>
            )}
            {deleted && (
              <p role="alert" className="m-0 mt-0.5 text-[var(--fail)]">
                These rules were deleted while you were reviewing, so nothing was saved. Your changes are still here
                until you close.
              </p>
            )}
          </div>
        );
      }}
    />
  );
}

function SharedBy({ names }: { names: string[] }) {
  const [all, setAll] = useState(false);
  const { shown, more } = sharedBy(names);
  return (
    <p className="m-0 mt-0.5">
      Also used by{" "}
      {all || more === 0 ? (
        listNames(names)
      ) : (
        <>
          {shown.join(", ")}{" "}
          <button type="button" className="cursor-pointer underline" onClick={() => setAll(true)}>
            and {more} more
          </button>
        </>
      )}
      .<span className="max-md:hidden">
        {" "}
        {names.length === 1 ? "Its next run reads" : "Their next runs read"} with the new rules too.
      </span>
    </p>
  );
}

function Hint({ status, uploaded }: { status: Instance["last_status"]; uploaded: boolean }) {
  return (
    <>
      Read from this source&apos;s {uploaded ? "files" : "folder"}. Nothing is saved until you click Save.
      {(status === "failed" || status === "cancelled") && (
        <span className="text-[var(--warn)]">
          {" "}
          The last run didn&apos;t complete, so what is in the graph may come from other rules.
        </span>
      )}
      {(status === "pending" || status === "running") && (
        <span className="text-[var(--warn)]"> A run of this source isn&apos;t finished yet.</span>
      )}
    </>
  );
}

function DeadEnd({
  title,
  children,
  action,
  onClose,
}: {
  title: string;
  children: ReactNode;
  action?: ReactNode;
  onClose: () => void;
}) {
  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
          <DialogDescription className="[overflow-wrap:anywhere]">{children}</DialogDescription>
        </DialogHeader>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>
            Close
          </Button>
          {action}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
