import { pageState, type PageStateStore } from "@/lib/page-state";

/** The page-state scope of one config's editor (#141); `isNew` is a
 * suggested draft, not saved yet. */
export function editorScope(configId: string, isNew: boolean): string {
  return isNew ? `rules:new:${configId}` : `rules:${configId}`;
}

/** Where an editor keeps which guided question it is on. */
export function stepKey(scope: string): string {
  return `${scope}.step`;
}

/** Where an editor keeps whether it shows the review or the rules. */
export function viewKey(scope: string): string {
  return `${scope}.view`;
}

/** Drops what an editor kept under `scope`, so the next one starts afresh: a
 * review of a source's rules (#215) is not kept once closed. */
export function forgetEditor(scope: string, store: PageStateStore = pageState): void {
  for (const key of ["step", "openKey", "sample", "preview", "drawerOpen", "view"]) store.delete(`${scope}.${key}`);
}

/** Makes the config's editor open on the first guided question (#155): for a
 * config just made from the default rules, or just suggested. */
export function startGuided(configId: string, isNew: boolean, store: PageStateStore = pageState): void {
  const scope = editorScope(configId, isNew);
  store.set(stepKey(scope), 0);
  // A draft suggested again under the same id opens on its review (#184).
  store.delete(viewKey(scope));
}

/** What the Rules page shows before its editor (#75). The configs list is
 * checked first: when it fails, `/rules` never learns a config id, so the
 * detail query never runs and would otherwise leave the page loading
 * forever. An error only replaces the page while there is no data: TanStack
 * keeps the data on a failed background refetch, and swapping the editor
 * out then would drop unsaved edits. */
export type RulesPageState = "configs-error" | "no-configs" | "config-error" | "loading" | "ready";

export function rulesPageState(
  configs: { isError: boolean; isSuccess: boolean; count: number },
  detail: { isError: boolean; hasData: boolean },
): RulesPageState {
  if (configs.isError && configs.count === 0) return "configs-error";
  if (configs.isSuccess && configs.count === 0) return "no-configs";
  if (detail.isError && !detail.hasData) return "config-error";
  if (!detail.hasData) return "loading";
  return "ready";
}

/** Whether leaving for `to` would lose unsaved edits, so the page asks first
 * (ADR-0042). Edits are never kept for a later visit (#141): leaving means
 * discarding them. */
export function leavingLosesEdits(dirty: boolean, from: string, to: string): boolean {
  return dirty && from !== to;
}

/** The config `/rules` opens: the one the user last had open in this tab
 * (#141), if it still exists, else the first. */
export function openingConfigId(configs: { id: string }[], last: string | undefined): string | undefined {
  return configs.find((c) => c.id === last)?.id ?? configs[0]?.id;
}
