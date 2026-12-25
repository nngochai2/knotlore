import { afterEach, describe, expect, it, vi } from "vitest";

import { applyUpdate, createPageStateStore, recordScroll, restoredScroll } from "@/lib/page-state";

afterEach(() => vi.unstubAllGlobals());

describe("page-state store (#141)", () => {
  it("keeps a value after the page that set it is gone", () => {
    const store = createPageStateStore();
    store.set("graph.search", "REQ-12");
    // Nothing on unmount touches the store: coming back reads the same value.
    expect(store.get("graph.search")).toBe("REQ-12");
  });

  it("starts empty after a reload, and never touches web storage", async () => {
    const touched: string[] = [];
    const spy = (name: string) =>
      new Proxy({}, { get: (_, prop) => (touched.push(`${name}.${String(prop)}`), () => null) });
    vi.stubGlobal("sessionStorage", spy("sessionStorage"));
    vi.stubGlobal("localStorage", spy("localStorage"));

    const first = await import("@/lib/page-state");
    first.pageState.set("ingest.step", 3);
    vi.resetModules();
    const reloaded = await import("@/lib/page-state");

    expect(reloaded.pageState.has("ingest.step")).toBe(false);
    expect(touched).toEqual([]);
  });

  it("tells subscribers about set and delete, not about init", () => {
    const store = createPageStateStore();
    const heard = vi.fn();
    store.subscribe(heard);
    store.init("a", 1);
    expect(heard).not.toHaveBeenCalled();
    store.set("a", 2);
    store.set("a", 2);
    store.delete("a");
    expect(heard).toHaveBeenCalledTimes(2);
  });

  it("drops a scope's keys when it is claimed for another origin", () => {
    const store = createPageStateStore();
    expect(store.claim("ingest", "entry-1")).toBe(true);
    store.set("ingest.step", 3);
    store.set("ingestion.other", 1);

    expect(store.claim("ingest", "entry-1")).toBe(false);
    expect(store.get("ingest.step")).toBe(3);

    expect(store.claim("ingest", "entry-2")).toBe(true);
    expect(store.has("ingest.step")).toBe(false);
    expect(store.get("ingestion.other")).toBe(1);
  });

  it("applies updates as useState does", () => {
    expect(applyUpdate(5, 1)).toBe(5);
    expect(applyUpdate((n: number) => n + 1, 1)).toBe(2);
  });
});

describe("scroll positions (#141)", () => {
  it("are kept per page and per Instance, so one Instance's position isn't another's", () => {
    const store = createPageStateStore();
    recordScroll(store, "instance:a", 640);
    expect(restoredScroll(store, "instance:a")).toBe(640);
    expect(restoredScroll(store, "instance:b")).toBeUndefined();
    expect(restoredScroll(store, "instances")).toBeUndefined();
  });
});
