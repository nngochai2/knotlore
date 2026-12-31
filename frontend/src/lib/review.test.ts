import { describe, expect, it } from "vitest";

import type { Suggestion } from "@/api/configs";
import { expectedIds, inOrderOf, offLayouts, onLayouts, readFirst, turnOff, turnOn } from "@/lib/review";

function suggestion(id: string, more: Partial<Suggestion> = {}): Suggestion {
  return {
    id: `layout:${id}`,
    label: `Layout ${id}`,
    evidence: "",
    applied: false,
    path: ["layouts"],
    value: { id, name: id, kind: "table" },
    sample_count: 1,
    samples: [],
    prefixes: [],
    doubt: "",
    likely: true,
    ...more,
  };
}

const ids = (data: { layouts?: unknown }) => ((data.layouts ?? []) as { id: string }[]).map((l) => l.id);
const a = suggestion("a", { applied: true });
const b = suggestion("b", { applied: true });
const c = suggestion("c");
const drafted = { layouts: [a.value, b.value] };

describe("turning a layout off and on", () => {
  it("removes it, and puts a drafted one back where it was", () => {
    const off = turnOff(drafted, a);
    expect(ids(off)).toEqual(["b"]);
    expect(ids(turnOn(off, a, drafted))).toEqual(["a", "b"]);
  });

  it("adds an unsure one last, and can try it first", () => {
    const on = turnOn(drafted, c, drafted);
    expect(ids(on)).toEqual(["a", "b", "c"]);
    expect(ids(readFirst(on, "c"))).toEqual(["c", "a", "b"]);
    expect(turnOff(readFirst(on, "c"), c)).toEqual(drafted);
  });

  it("undoes trying one first, keeping what else changed", () => {
    const tried = readFirst(turnOn(drafted, c, drafted), "c");
    expect(ids(inOrderOf(turnOff(tried, a), ["a", "b", "c"]))).toEqual(["b", "c"]);
  });

  it("removes the key with the last one", () => {
    expect(turnOff({ layouts: [c.value] }, c)).toEqual({});
  });
});

describe("the layouts of a review", () => {
  it("can't turn the last drafted one off", () => {
    const items = onLayouts({ layouts: [a.value] }, [a, b], undefined, drafted);
    expect(items.map((i) => [i.id, i.locked])).toEqual([["a", true]]);
  });

  it("can turn off the only one the user turned on, when nothing was drafted", () => {
    expect(onLayouts({ layouts: [c.value] }, [c], undefined, {})[0]!.locked).toBe(false);
  });

  it("has each one's counts from the preview, none read being zero", () => {
    const summary = { id: "b", requirement_count: 4, document_count: 2, examples: [], long_count: 0, long: [] };
    const items = onLayouts(drafted, [a, b], [summary], drafted);
    expect(items.map((i) => i.summary?.requirement_count ?? 0)).toEqual([0, 4]);
  });

  it("lists turned-off drafted ones first, then likely ones by their sample count", () => {
    const unlikely = suggestion("uc", { likely: false, sample_count: 90 });
    const small = suggestion("small", { sample_count: 2 });
    const big = suggestion("big", { sample_count: 20 });
    const off = offLayouts({ layouts: [b.value] }, [unlikely, small, a, big, b]);
    expect(off.map((s) => s.id)).toEqual(["layout:a", "layout:big", "layout:small", "layout:uc"]);
  });
});

describe("the IDs the rules expect", () => {
  it("reads each pattern once, in words", () => {
    const data = {
      id_pattern: String.raw`^BR[-\s]*(\d+)$`,
      layouts: [{ id: "a" }, { id: "b", id_pattern: String.raw`^FR[-\s]*(\d+)$` }],
    };
    expect(expectedIds(data)).toEqual(["BR-123", "FR-123"]);
  });
});
