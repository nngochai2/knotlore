import { describe, expect, it, vi } from "vitest";

import { ApiError } from "@/api/http";
import {
  guardRemoval,
  guardSave,
  runNotice,
  saveWarning,
  sharedBy,
  sharingSources,
  totalWith,
} from "@/lib/source-review";

const source = (id: string, config: string | null, type = "docx") => ({
  id,
  name: `Source ${id}`,
  source_type: type,
  last_config_id: config,
});

describe("sources that share the rules", () => {
  it("are the other Word sources whose last run used them", () => {
    const all = [source("a", "r"), source("b", "r"), source("c", "other"), source("d", null), source("e", "r", "git")];
    expect(sharingSources(all, { id: "a" }, "r")).toEqual(["Source b"]);
  });
});

describe("what the edited rules read, next to the saved ones", () => {
  it("names the saved total only for edited rules", () => {
    expect(totalWith(205, 212, true)).toBe("205 requirements (212 with the saved rules)");
    expect(totalWith(212, 212, false)).toBe("212 requirements");
  });

  it("is definite when fewer are read", () => {
    const warning = saveWarning(212, 205, null);
    expect(warning.fewer).toBe(true);
    expect(warning.text).toContain("7 fewer requirements");
  });

  it("does not take an equal or larger number as no loss", () => {
    for (const now of [212, 220]) {
      const warning = saveWarning(212, now, null);
      expect(warning.fewer).toBe(false);
      expect(warning.text).toContain("removes requirements the rules no longer read");
    }
  });
});

describe("edited rules without a count", () => {
  it("never get the words for counted ones", () => {
    const words = [
      saveWarning(212, null, "counting"),
      saveWarning(212, null, "failed"),
      saveWarning(212, null, null),
    ].map((w) => w.text);
    expect(words[0]).toContain("Counting");
    expect(words[1]).toContain("isn't known");
    expect(words[2]).toContain("aren't counted yet");
    for (const text of words) expect(text).not.toContain("Counts alone");
  });

  const count = (saved: number, now: number) => ({ saved: async () => saved, now: async () => now });

  it("are counted on Save, which asks when fewer are read", async () => {
    const ask = vi.fn(async () => false);
    expect(await guardRemoval({ saved: null, now: null }, count(24, 14), ask)).toBe(false);
    expect(ask).toHaveBeenCalledWith(expect.objectContaining({ title: "Fewer requirements are read" }));
    // The saved rules are counted again with the edit, on the folder as it is.
    expect(await guardRemoval({ saved: 20, now: null }, count(30, 24), ask)).toBe(false);
    expect(ask).toHaveBeenCalledTimes(2);
    ask.mockResolvedValue(true);
    expect(await guardRemoval({ saved: 24, now: null }, count(24, 24), ask)).toBe(true);
    expect(ask).toHaveBeenCalledTimes(2);
  });

  it("says when Save is counting, and stops before it asks or writes", async () => {
    const seen: string[] = [];
    const ask = async () => (seen.push("asked"), false);
    const counting = (on: boolean) => seen.push(on ? "counting" : "counted");
    await guardRemoval({ saved: null, now: null }, count(24, 14), ask, counting);
    expect(seen).toEqual(["counting", "counted", "asked"]);
    seen.length = 0;
    await guardRemoval({ saved: 24, now: 24 }, count(0, 0), ask, counting);
    expect(seen).toEqual([]);
  });

  it("asks when they can't be counted", async () => {
    const ask = vi.fn(async () => true);
    const broken = { saved: async () => 24, now: () => Promise.reject(new Error("gone")) };
    expect(await guardRemoval({ saved: null, now: null }, broken, ask)).toBe(true);
    expect(ask).toHaveBeenCalledWith(expect.objectContaining({ title: "Save without counting?" }));
  });

  it("doesn't ask again about counts already said beside Save", async () => {
    const ask = vi.fn();
    expect(await guardRemoval({ saved: 24, now: 14 }, count(0, 0), ask)).toBe(true);
    expect(ask).not.toHaveBeenCalled();
  });
});

describe("a long list of sources", () => {
  it("is cut to two names and a count", () => {
    expect(sharedBy(["a", "b", "c"])).toEqual({ shown: ["a", "b", "c"], more: 0 });
    expect(sharedBy(["a", "b", "c", "d", "e"])).toEqual({ shown: ["a", "b"], more: 3 });
  });
});

describe("running after saving", () => {
  it("says that other sources change at their own next run", () => {
    expect(runNotice([])).not.toContain("own next run");
    expect(runNotice(["Team B"])).toContain("Team B changes at its own next run");
    expect(runNotice(["B", "C"])).toContain("B and C change at their own next run");
  });
});

describe("saving over rules changed meanwhile", () => {
  const opened = { layouts: [1] };
  const notFound = () => new ApiError(404, { detail: "Config not found" });

  it("saves unchanged rules without asking", async () => {
    const ask = vi.fn();
    expect(await guardSave(opened, async () => ({ layouts: [1] }), ask)).toBe("save");
    expect(ask).not.toHaveBeenCalled();
  });

  it("asks, and does nothing when the user keeps reviewing", async () => {
    expect(await guardSave(opened, async () => ({ layouts: [2] }), async () => false)).toBe("keep");
  });

  it("checks again after 'save anyway', against what was last seen", async () => {
    const answers = [{ layouts: [2] }, { layouts: [3] }, { layouts: [3] }];
    const ask = vi.fn(async () => true);
    expect(await guardSave(opened, async () => answers.shift()!, ask)).toBe("save");
    expect(ask).toHaveBeenCalledTimes(2);
  });

  it("says when the rules were deleted", async () => {
    expect(await guardSave(opened, () => Promise.reject(notFound()), async () => true)).toBe("deleted");
  });

  it("passes any other failure on", async () => {
    await expect(guardSave(opened, () => Promise.reject(new Error("offline")), async () => true)).rejects.toThrow(
      "offline",
    );
  });
});
