import { describe, expect, it } from "vitest";

import { newRuleId } from "@/lib/rule-ids";

function sequence(...values: number[]): () => number {
  let i = 0;
  return () => values[i++ % values.length]!;
}

describe("newRuleId (ADR-0005)", () => {
  it("prefixes category signals with cs- and named extractions with ne-", () => {
    expect(newRuleId("category_signals", new Set(), sequence(0))).toMatch(/^cs-[0-9a-z]{6}$/);
    expect(newRuleId("named_extractions", new Set(), sequence(0))).toMatch(/^ne-[0-9a-z]{6}$/);
  });

  it("never returns an id that's already taken", () => {
    const first = newRuleId("category_signals", new Set(), sequence(0));
    const second = newRuleId("category_signals", new Set([first]), sequence(0, 0, 0, 0, 0, 0, 0.5));

    expect(second).not.toBe(first);
    expect(second).toMatch(/^cs-[0-9a-z]{6}$/);
  });
});
