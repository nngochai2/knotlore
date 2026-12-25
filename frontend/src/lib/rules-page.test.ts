import { describe, expect, it } from "vitest";

import { leavingLosesEdits, openingConfigId, rulesPageState } from "@/lib/rules-page";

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

describe("leavingLosesEdits (ADR-0042's unsaved-changes guard, kept by #141)", () => {
  it("asks before leaving this config with unsaved edits", () => {
    expect(leavingLosesEdits(true, "/rules/a", "/graph")).toBe(true);
    expect(leavingLosesEdits(true, "/rules/a", "/rules/b")).toBe(true);
    expect(leavingLosesEdits(true, "/rules/a", "/rules")).toBe(true);
  });

  it("lets the user go without asking when nothing is unsaved or the path stays", () => {
    expect(leavingLosesEdits(false, "/rules/a", "/graph")).toBe(false);
    expect(leavingLosesEdits(true, "/rules/a", "/rules/a")).toBe(false);
  });
});

describe("openingConfigId (#141)", () => {
  const configs = [{ id: "a" }, { id: "b" }];

  it("reopens the config the user last had open", () => {
    expect(openingConfigId(configs, "b")).toBe("b");
  });

  it("opens the first config when there is none, or the last one is gone", () => {
    expect(openingConfigId(configs, undefined)).toBe("a");
    expect(openingConfigId(configs, "deleted")).toBe("a");
    expect(openingConfigId([], "b")).toBeUndefined();
  });
});
