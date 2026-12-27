import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { listInstances } from "@/api/instances";
import { listConfigs } from "@/api/configs";
import { configTitle, displaySourcePath, sinkLabel, sourceLabel } from "@/lib/registry";
import { StatusBadge } from "@/components/status-badge";
import { cn } from "@/lib/utils";
import { useRestoredScroll } from "@/hooks/use-page-state";

/** One column template for the header and every row, so they line up: each is
 * its own grid, so no track may size to its content. */
const COLUMNS = "grid break-words lg:grid-cols-[minmax(0,1.2fr)_minmax(0,1.8fr)_minmax(0,1.2fr)_4rem_12rem] items-center gap-3.5 px-4.5";

export function Instances() {
  const instancesQuery = useQuery({ queryKey: ["instances"], queryFn: listInstances });
  const configsQuery = useQuery({ queryKey: ["configs"], queryFn: listConfigs });

  const instances = instancesQuery.data?.instances ?? [];
  // The list has no filters or panels; its scroll position is its page
  // state (#141).
  useRestoredScroll("instances", instancesQuery.data !== undefined);
  const configs = configsQuery.data?.configs ?? [];

  return (
    <div className="pb-10">
      <div className="mb-3 flex items-center justify-between">
        <h1 className="text-lg font-semibold text-[var(--ink)]">Instances</h1>
      </div>

      <div className="flex flex-col gap-2.5">
        {instancesQuery.isPending && <p className="text-sm text-[var(--ink-faint)]">Loading instances…</p>}
        {instancesQuery.isError && (
          <p className="text-sm text-[var(--fail)]">
            Couldn't load instances.{" "}
            <button type="button" className="cursor-pointer underline" onClick={() => instancesQuery.refetch()}>
              Retry
            </button>
          </p>
        )}
        {instances.length === 0 && instancesQuery.isSuccess && (
          <p className="text-sm text-[var(--ink-faint)]">
            No instances yet — start one from the Ingest page.
          </p>
        )}
        {instances.length > 0 && (
          // The transparent border keeps the headings on the rows' columns.
          <div className={cn(COLUMNS, "hidden lg:grid border border-transparent text-xs font-semibold text-[var(--ink-faint)]")}>
            <div>Name</div>
            <div>Source</div>
            <div>Destination and config</div>
            <div>Runs</div>
            <div className="text-right">Last run</div>
          </div>
        )}
        {instances.map((instance) => {
          const source = displaySourcePath(instance.source_path);
          return (
            <Link
              key={instance.id}
              to={`/instances/${instance.id}`}
              className={cn(
                COLUMNS,
                "cursor-pointer rounded-lg border border-[var(--border)] py-3.5 transition-colors hover:border-[var(--accent)]",
              )}
            >
              <div className="text-sm font-bold">{instance.name}</div>
              <div className="text-xs text-[var(--ink-muted)]">
                {sourceLabel(instance.source_type)}
                <br />
                {source.sample && (
                  <span className="mr-1 rounded bg-[var(--surface-2)] px-1.5 py-0.5 text-[11px] font-medium">
                    Sample data
                  </span>
                )}
                <span className="break-all text-[var(--ink-faint)]">{source.path}</span>
              </div>
              <div className="text-xs text-[var(--ink-muted)]">
                {sinkLabel(instance.sinks)}
                <br />
                <span className="text-[var(--ink-faint)]">{configTitle(configs, instance.last_config_id)}</span>
              </div>
              <div className="text-xs text-[var(--ink-muted)]">
                {instance.job_count} run{instance.job_count === 1 ? "" : "s"}
              </div>
              <div className="lg:text-right text-xs text-[var(--ink-muted)]">
                {instance.last_status && (
                  <StatusBadge status={instance.last_status} outcomes={instance.last_job_outcomes} />
                )}
                <br />
                {instance.last_run_at ? new Date(instance.last_run_at).toLocaleString() : "—"}
              </div>
            </Link>
          );
        })}
      </div>
    </div>
  );
}
