import { describe, expect, it } from "vitest";

import { rulesPageState } from "@/lib/rules-page";

const configsOk = { isError: false, isSuccess: true, count: 2 };
const detailOk = { isError: false, hasData: true };
const detailPending = { isError: false, hasData: false };

describe("rulesPageState", () => {
  it("shows the configs error when the configs list fails, instead of loading forever (#75)", () => {
    // With no configs, /rules never learns a config id, so the detail query
    // never runs: only the configs query can say what went wrong.
    expect(rulesPageState({ isError: true, isSuccess: false, count: 0 }, detailPending)).toBe("configs-error");
  });

  it("shows the configs error even if the config in the URL loaded", () => {
    expect(rulesPageState({ isError: true, isSuccess: false, count: 0 }, detailOk)).toBe("configs-error");
  });

  it("keeps the editor when a background refetch fails after data loaded", () => {
    // TanStack keeps the data but sets isError on a failed refetch (window
    // focus, a backend blip): replacing the editor would drop unsaved edits.
    expect(rulesPageState({ isError: true, isSuccess: false, count: 2 }, detailOk)).toBe("ready");
    expect(rulesPageState(configsOk, { isError: true, hasData: true })).toBe("ready");
  });

  it("says there are no configs when the list is empty", () => {
    expect(rulesPageState({ isError: false, isSuccess: true, count: 0 }, detailPending)).toBe("no-configs");
  });

  it("shows the config error when the selected config fails", () => {
    expect(rulesPageState(configsOk, { isError: true, hasData: false })).toBe("config-error");
  });

  it("is loading until the selected config arrives", () => {
    expect(rulesPageState({ isError: false, isSuccess: false, count: 0 }, detailPending)).toBe("loading");
    expect(rulesPageState(configsOk, detailPending)).toBe("loading");
  });

  it("is ready once the selected config has loaded", () => {
    expect(rulesPageState(configsOk, detailOk)).toBe("ready");
  });
});
