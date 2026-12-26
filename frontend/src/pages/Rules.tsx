/** The Rules page (#11; spec §9; ADR-0024, ADR-0042): picks a config and
 * shows it in the Rules editor (`components/rules-editor.tsx`), which the
 * Ingest wizard also opens in a side panel (#152).
 *
 * The config last open is page state (#141, ADR-0045): `/rules` opens it
 * again after a move to another tab and back.
 *
 * "Suggest from a folder" (#153) opens a draft read from a folder in the
 * Ingest wizard's side panel. The page's own editor steps aside meanwhile, as
 * a router has one leave guard; with unsaved edits it asks first. */
import { useCallback, useEffect, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";

import { getConfig, listConfigs, type ConfigDetail } from "@/api/configs";
import { apiErrorMessage } from "@/api/http";
import { useConfirm } from "@/components/confirm-dialog";
import { RulesEditor } from "@/components/rules-editor";
import { RulesPanel } from "@/components/rules-panel";
import { SuggestDialog } from "@/components/suggest-dialog";
import { Button } from "@/components/ui/button";
import { usePageState } from "@/hooks/use-page-state";
import { closeRulesPanel } from "@/lib/ingest-config";
import { openingConfigId, rulesPageState, startGuided } from "@/lib/rules-page";
import type { SuggestedDraft } from "@/lib/suggest";

export function Rules() {
  const { configId } = useParams();
  const navigate = useNavigate();
  const configsQuery = useQuery({ queryKey: ["configs"], queryFn: listConfigs });
  const configs = configsQuery.data?.configs ?? [];

  // /rules opens the config the user last had open, or the first.
  const [lastConfigId, setLastConfigId] = usePageState<string | undefined>("rules.configId", undefined);
  const openingId = openingConfigId(configs, lastConfigId);
  useEffect(() => {
    if (configId === undefined && openingId) navigate(`/rules/${openingId}`, { replace: true });
  }, [configId, openingId, navigate]);

  const detailQuery = useQuery({
    queryKey: ["configs", configId],
    queryFn: () => getConfig(configId!),
    enabled: configId !== undefined,
  });

  const loadedId = detailQuery.data?.id;
  useEffect(() => {
    if (loadedId !== undefined) setLastConfigId(loadedId);
  }, [loadedId, setLastConfigId]);

  // Suggest from a folder (#153): the dialog, then the draft in the side panel.
  const confirm = useConfirm();
  const [asking, setAsking] = useState(false);
  const [suggested, setSuggested] = useState<SuggestedDraft | null>(null);
  const dirty = useRef(false);
  const onDirtyChange = useCallback((value: boolean) => {
    dirty.current = value;
  }, []);
  const startSuggesting = async () => {
    if (await closeRulesPanel(dirty.current, detailQuery.data?.title ?? "this config", confirm)) setAsking(true);
  };
  const onSuggestedSaved = (detail: ConfigDetail) => {
    setSuggested(null);
    navigate(`/rules/${detail.id}`);
  };
  const suggesting = (
    <>
      {asking && (
        <SuggestDialog
          takenIds={configs.map((c) => c.id)}
          onClose={() => setAsking(false)}
          onSuggested={(draft) => {
            dirty.current = false;
            setAsking(false);
            startGuided(draft.detail.id, true);
            setSuggested(draft);
          }}
        />
      )}
      {suggested && (
        <RulesPanel
          key={suggested.detail.id}
          suggested={suggested}
          configs={configs}
          onClose={() => setSuggested(null)}
          onSaved={onSuggestedSaved}
        />
      )}
    </>
  );
  const suggestButton = (
    <Button size="sm" variant="outline" onClick={() => void startSuggesting()}>
      Suggest from a folder
    </Button>
  );

  const state = rulesPageState(
    { isError: configsQuery.isError, isSuccess: configsQuery.isSuccess, count: configs.length },
    { isError: detailQuery.isError, hasData: detailQuery.data !== undefined },
  );
  if (state === "configs-error") {
    return (
      <ErrorMessage onRetry={() => configsQuery.refetch()}>
        Couldn't load configs: {apiErrorMessage(configsQuery.error)}
      </ErrorMessage>
    );
  }
  if (state === "no-configs") {
    return (
      <>
        <Message>No rule configs yet. Suggest some from a folder, or add a YAML file to the configs folder.</Message>
        <div className="mt-3">{suggestButton}</div>
        {suggesting}
      </>
    );
  }
  if (state === "config-error") {
    return (
      <ErrorMessage onRetry={() => detailQuery.refetch()}>
        Couldn't load this config: {apiErrorMessage(detailQuery.error)}
      </ErrorMessage>
    );
  }
  // `!detailQuery.data` narrows the type for the editor; it holds whenever
  // the state is "loading".
  if (state === "loading" || !detailQuery.data) return <Message>Loading…</Message>;

  // While a suggested draft is open, the panel's editor is the only one.
  if (suggested) return <>{suggesting}</>;

  // Keyed by config, so switching config starts a fresh draft.
  return (
    <>
      <RulesEditor
        key={detailQuery.data.id}
        saved={detailQuery.data}
        configs={configs}
        onSwitchConfig={(id) => navigate(`/rules/${id}`)}
        onDirtyChange={onDirtyChange}
        toolbarEnd={suggestButton}
      />
      {suggesting}
    </>
  );
}

function Message({ children }: { children: React.ReactNode }) {
  return <p className="pt-4 text-sm text-[var(--ink-faint)]">{children}</p>;
}

/** A load failure with Retry, styled like the Instances page's. */
function ErrorMessage({ children, onRetry }: { children: React.ReactNode; onRetry: () => void }) {
  return (
    <p className="pt-4 text-sm text-[var(--fail)]">
      {children}{" "}
      <button type="button" className="cursor-pointer underline" onClick={onRetry}>
        Retry
      </button>
    </p>
  );
}
