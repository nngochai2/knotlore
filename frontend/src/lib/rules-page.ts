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
