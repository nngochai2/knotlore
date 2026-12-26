/** The Rules page (#11; spec §9; ADR-0024, ADR-0042): picks a config and
 * shows it in the Rules editor (`components/rules-editor.tsx`), which the
 * Ingest wizard also opens in a side panel (#152).
 *
 * The config last open is page state (#141, ADR-0045): `/rules` opens it
 * again after a move to another tab and back. */
import { useEffect } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";

import { getConfig, listConfigs } from "@/api/configs";
import { apiErrorMessage } from "@/api/http";
import { RulesEditor } from "@/components/rules-editor";
import { usePageState } from "@/hooks/use-page-state";
import { openingConfigId, rulesPageState } from "@/lib/rules-page";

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
    return <Message>No rule configs yet. Add a YAML file to the configs folder to edit it here.</Message>;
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

  // Keyed by config, so switching config starts a fresh draft.
  return (
    <RulesEditor
      key={detailQuery.data.id}
      saved={detailQuery.data}
      configs={configs}
      onSwitchConfig={(id) => navigate(`/rules/${id}`)}
    />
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
