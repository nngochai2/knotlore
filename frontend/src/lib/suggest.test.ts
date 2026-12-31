import { describe, expect, it } from "vitest";

import type { ConfigSuggestion, Suggestion } from "@/api/configs";
import {
  addSuggestion,
  canSuggest,
  evidenceParts,
  groupFindings,
  hasSuggestion,
  removeSuggestion,
  sampledNotice,
  suggestedDraft,
  suggestedName,
} from "@/lib/suggest";

const keyword: Suggestion = {
  id: "keyword:builds on",
  label: "“builds on” → EXTENDS",
  evidence: "phrase `builds on` before links in 1 note → EXTENDS",
  sample_count: 0, samples: [], prefixes: [], doubt: "", likely: true, applied: false,
  path: ["rel_keywords", "builds on"],
  value: "EXTENDS",
};

const signal: Suggestion = {
  id: "category:reporting",
  label: "Category signal: Reporting",
  evidence: "column `Category`: `Reporting` in 2 rows",
  sample_count: 0, samples: [], prefixes: [], doubt: "", likely: true, applied: false,
  path: ["category_signals"],
  value: { id: "cs-suggested-reporting", name: "Reporting", pattern: "\\bReporting\\b", flags: "IGNORECASE" },
};

const result: ConfigSuggestion = {
  source_type: "obsidian",
  draft: { name: "Suggested rules", main_folder: "Notes", rel_keywords: { uses: "USES" } },
  json_schema: { title: "schema" },
  suggestions: [keyword],
  unmapped: [{ subject: "Java/", reason: "no_matching_type", evidence: "`Java/`: 25 notes, no matching type" }],
  sampled: false,
  scanned: 10,
  found: 10,
};

describe("suggestedDraft", () => {
  it("is an unsaved config named after the Instance, under an id not taken", () => {
    const draft = suggestedDraft(result, { instanceName: "Team vault", takenIds: ["team-vault-rules-suggested"], sourcePath: "/v" });
    expect(draft.detail).toEqual({
      id: "team-vault-rules-suggested-2",
      source_type: "obsidian",
      title: "Team vault rules (suggested)",
      data: { name: "Team vault rules (suggested)", main_folder: "Notes", rel_keywords: { uses: "USES" } },
      json_schema: { title: "schema" },
    });
    expect(draft.sourcePath).toBe("/v");
    expect(draft.notice).toBeNull();
  });

  it("leaves uncertain suggestions out of the draft", () => {
    const draft = suggestedDraft(result, { instanceName: "V", takenIds: [], sourcePath: "/v" });
    expect(hasSuggestion(draft.detail.data, keyword)).toBe(false);
  });

  it("names a blank Instance's draft after the folder", () => {
    expect(suggestedName("  ")).toBe("Folder rules (suggested)");
  });
});

describe("sampledNotice", () => {
  it("says how much of the folder was read", () => {
    expect(sampledNotice({ ...result, sampled: true, scanned: 2000, found: 3412 })).toBe(
      "Only part of your folder was read: 2,000 of 3,412 notes. The suggestions are based on those.",
    );
    expect(sampledNotice({ ...result, source_type: "docx", sampled: true, scanned: 50, found: 80 })).toContain(
      "50 of 80 Word files",
    );
  });

  it("is null for a folder read whole", () => {
    expect(sampledNotice(result)).toBeNull();
  });
});

describe("ticking a suggestion", () => {
  it("puts a map value in and takes it out again", () => {
    const data = { rel_keywords: { uses: "USES" } };
    const added = addSuggestion(data, keyword);
    expect(added).toEqual({ rel_keywords: { uses: "USES", "builds on": "EXTENDS" } });
    expect(hasSuggestion(added, keyword)).toBe(true);
    expect(removeSuggestion(added, keyword)).toEqual(data);
    expect(data).toEqual({ rel_keywords: { uses: "USES" } }); // not changed in place
  });

  it("adds a list item once, by id, and removes only it", () => {
    const data = { category_signals: [{ id: "cs-a", name: "A", pattern: "a" }] };
    const added = addSuggestion(addSuggestion(data, signal), signal);
    expect(added.category_signals).toHaveLength(2);
    expect(removeSuggestion(added, signal)).toEqual(data);
  });

  it("creates the map when the draft has none", () => {
    expect(addSuggestion({}, keyword)).toEqual({ rel_keywords: { "builds on": "EXTENDS" } });
  });
});

describe("groupFindings", () => {
  it("groups by reason in a fixed order and drops empty groups", () => {
    const groups = groupFindings([
      { subject: "Templates/", reason: "not_included", evidence: "" },
      { subject: "Java/", reason: "no_matching_type", evidence: "" },
    ]);
    expect(groups.map((g) => g.title)).toEqual(["No matching type", "Not included"]);
  });
});

describe("evidenceParts", () => {
  it("splits out inline code", () => {
    expect(evidenceParts("folder `Architecture/`: 23 notes → ARCHITECTURE")).toEqual([
      { text: "folder ", code: false },
      { text: "Architecture/", code: true },
      { text: ": 23 notes → ARCHITECTURE", code: false },
    ]);
  });
});

describe("canSuggest", () => {
  it("is for Obsidian and Word folders only", () => {
    expect(canSuggest("obsidian")).toBe(true);
    expect(canSuggest("docx")).toBe(true);
    expect(canSuggest("azure_devops")).toBe(false);
  });
});

describe("ticking a layout in a draft without layouts", () => {
  const layout = (id: string): Suggestion => ({
    id: `layout:${id}`,
    label: "Table layout",
    evidence: "",
    sample_count: 0, samples: [], prefixes: [], doubt: "", likely: true, applied: false,
    path: ["layouts"],
    value: { id, name: id, kind: "table", id_headers: ["ID"], text_headers: ["Description"] },
  });

  it("makes the list, removes it with the last one, and makes it again", () => {
    const data = { name: "Rules" };
    const added = addSuggestion(data, layout("ly-1"));
    expect(added).toEqual({ name: "Rules", layouts: [layout("ly-1").value] });
    expect(hasSuggestion(added, layout("ly-1"))).toBe(true);

    const removed = removeSuggestion(added, layout("ly-1"));
    expect(removed).toStrictEqual(data);
    expect(addSuggestion(removed, layout("ly-1"))).toEqual(added);
  });

  it("keeps the list while another layout is in it", () => {
    const both = addSuggestion(addSuggestion({}, layout("ly-1")), layout("ly-2"));
    expect(removeSuggestion(both, layout("ly-1"))).toEqual({ layouts: [layout("ly-2").value] });
  });
});
