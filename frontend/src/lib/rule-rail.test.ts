import { describe, expect, it } from "vitest";

import { addRule, deleteRule, entryKeysWithErrors, railEntries, sameConfig } from "@/lib/rule-rail";

const ruleSchema = {
  type: "object",
  required: ["id", "name", "pattern"],
  properties: { id: { type: "string" }, name: { type: "string" }, pattern: { type: "string" } },
};

const docxSchema = {
  type: "object",
  required: ["name", "node_label", "id_pattern"],
  properties: {
    name: { type: "string" },
    node_label: { type: "string" },
    id_pattern: { type: "string" },
    category_signals: { type: "array", items: ruleSchema },
    named_extractions: { type: "array", items: ruleSchema },
  },
  additionalProperties: false,
};

const docxData = {
  name: "BR",
  node_label: "REQUIREMENT",
  id_pattern: "^BR-\\d+$",
  category_signals: [{ id: "cs-sql", name: "SQLView", pattern: "view" }],
  named_extractions: [{ id: "ne-views", name: "views", pattern: "v" }],
};

const obsidianSchema = {
  type: "object",
  required: ["include_folders", "tags_folder"],
  properties: {
    include_folders: { type: "array", items: { type: "string" } },
    tags_folder: { type: "string" },
    type_signals: { type: "object", additionalProperties: { type: "array", items: { type: "string" } } },
  },
};

describe("railEntries for a docx rule file", () => {
  const entries = railEntries("docx", docxData, docxSchema);

  it("lists file settings, then each signal and extraction by name", () => {
    expect(entries.map((e) => [e.group, e.label])).toEqual([
      ["File", "File settings"],
      ["Category signals", "SQLView"],
      ["Named extractions", "views"],
    ]);
  });

  it("edits file settings without the rule lists", () => {
    const settings = entries[0]!;

    expect(Object.keys(settings.schema.properties ?? {})).toEqual(["name", "node_label", "id_pattern"]);
    expect(settings.read(docxData)).toEqual({ name: "BR", node_label: "REQUIREMENT", id_pattern: "^BR-\\d+$" });

    const written = settings.write(docxData, { name: "Renamed", node_label: "REQUIREMENT", id_pattern: "x" });
    expect(written).toEqual({ ...docxData, name: "Renamed", id_pattern: "x" });
    expect(docxData.name).toBe("BR"); // not mutated
  });

  it("edits one rule with its id read-only", () => {
    const signal = entries[1]!;

    expect(signal.schema).toEqual(ruleSchema);
    expect(signal.readOnlyFields).toEqual(["id"]);
    expect(signal.read(docxData)).toEqual({ id: "cs-sql", name: "SQLView", pattern: "view" });

    const written = signal.write(docxData, { id: "cs-sql", name: "SqlView", pattern: "view" });
    expect(written.category_signals).toEqual([{ id: "cs-sql", name: "SqlView", pattern: "view" }]);
    expect(written.named_extractions).toBe(docxData.named_extractions);
  });

  it("labels a rule with no name yet by its id", () => {
    const [, unnamed] = railEntries(
      "docx",
      { ...docxData, category_signals: [{ id: "cs-new", name: "", pattern: "" }] },
      docxSchema,
    );
    expect(unnamed!.label).toBe("cs-new");
  });
});

describe("railEntries for configs without rule lists", () => {
  const data = { include_folders: ["Project"], tags_folder: "Tags" };
  const entries = railEntries("obsidian", data, obsidianSchema);

  it("lists one entry per top-level setting, in schema order", () => {
    expect(entries.map((e) => [e.group, e.label])).toEqual([
      ["Settings", "Include folders"],
      ["Settings", "Tags folder"],
      ["Settings", "Type signals"],
    ]);
  });

  it("edits just that setting", () => {
    const tags = entries[1]!;

    expect(tags.schema).toEqual({
      type: "object",
      properties: { tags_folder: { type: "string" } },
      required: ["tags_folder"],
    });
    expect(tags.read(data)).toEqual({ tags_folder: "Tags" });
    expect(tags.write(data, { tags_folder: "Labels" })).toEqual({ ...data, tags_folder: "Labels" });
  });

  it("drops an optional setting the form cleared", () => {
    const typeSignals = entries[2]!;
    const withSignals = { ...data, type_signals: { TASK: ["bug"] } };

    expect(typeSignals.write(withSignals, {})).toEqual(data);
  });
});

describe("adding and deleting rules", () => {
  it("appends a new rule with a fresh id and an empty name and pattern", () => {
    const { data, key } = addRule(docxData, "category_signals", () => 0);

    expect(data.category_signals).toEqual([
      { id: "cs-sql", name: "SQLView", pattern: "view" },
      { id: "cs-000000", name: "", pattern: "" },
    ]);
    expect(key).toBe("category_signals/cs-000000");
    expect(docxData.category_signals).toHaveLength(1); // not mutated
  });

  it("starts a rule list that doesn't exist yet", () => {
    const { named_extractions: _omitted, ...withoutExtractions } = docxData;
    const { data } = addRule(withoutExtractions, "named_extractions", () => 0);

    expect(data.named_extractions).toEqual([{ id: "ne-000000", name: "", pattern: "" }]);
  });

  it("deletes a rule by id, leaving the other list alone", () => {
    const data = deleteRule(docxData, "category_signals", "cs-sql");

    expect(data.category_signals).toEqual([]);
    expect(data.named_extractions).toBe(docxData.named_extractions);
  });
});

describe("entryKeysWithErrors", () => {
  it("maps a docx rule's error to that rule, and anything else to file settings", () => {
    const keys = entryKeysWithErrors("docx", docxData, [
      { path: "/named_extractions/0/pattern" },
      { path: "", missingProperty: "node_label" },
      { path: "/id_pattern" },
    ]);

    expect([...keys].sort()).toEqual(["named_extractions/ne-views", "settings"]);
  });

  it("maps a whole rule list's error to file settings", () => {
    expect([...entryKeysWithErrors("docx", docxData, [{ path: "/category_signals" }])]).toEqual(["settings"]);
  });

  it("maps a setting's error, or its absence, to that setting", () => {
    const keys = entryKeysWithErrors("obsidian", {}, [
      { path: "/include_folders/0" },
      { path: "", missingProperty: "tags_folder" },
    ]);

    expect([...keys].sort()).toEqual(["include_folders", "tags_folder"]);
  });

  it("accepts the backend's slash-joined paths without a leading slash", () => {
    expect([...entryKeysWithErrors("obsidian", {}, [{ path: "tags_folder" }])]).toEqual(["tags_folder"]);
  });
});

describe("setting labels", () => {
  it("uses a setting's schema title when it has one", () => {
    const [entry] = railEntries("azure_devops", {}, {
      type: "object",
      properties: { verify_tls: { type: "boolean", title: "Verify TLS certificates" } },
    });

    expect(entry!.label).toBe("Verify TLS certificates");
  });
});

describe("edit safety", () => {
  it("keeps a rule's id even if the form data carries another", () => {
    const signal = railEntries("docx", docxData, docxSchema)[1]!;

    const written = signal.write(docxData, { id: "cs-changed", name: "SQLView", pattern: "view" });
    expect((written.category_signals as { id: string }[])[0]!.id).toBe("cs-sql");
  });

  it("leaves the config alone when the rule being written is gone", () => {
    const signal = railEntries("docx", docxData, docxSchema)[1]!;
    const withoutIt = deleteRule(docxData, "category_signals", "cs-sql");

    expect(signal.write(withoutIt, { id: "cs-sql", name: "x", pattern: "y" })).toBe(withoutIt);
  });

  it("keeps the config's key order when file settings are written", () => {
    const settings = railEntries("docx", docxData, docxSchema)[0]!;

    const written = settings.write(docxData, { id_pattern: "x", node_label: "REQUIREMENT", name: "BR" });
    expect(Object.keys(written)).toEqual(Object.keys(docxData));
  });

  it("tells which entries are rules, and which rule", () => {
    const [settings, signal] = railEntries("docx", docxData, docxSchema);

    expect(settings!.rule).toBeNull();
    expect(signal!.rule).toEqual({ list: "category_signals", id: "cs-sql" });
  });
});

describe("sameConfig", () => {
  it("ignores key order, at any depth", () => {
    expect(sameConfig({ a: 1, b: { c: [1, { d: 2, e: 3 }] } }, { b: { c: [1, { e: 3, d: 2 }] }, a: 1 })).toBe(true);
  });

  it("notices a changed, added or removed value", () => {
    expect(sameConfig({ a: 1 }, { a: 2 })).toBe(false);
    expect(sameConfig({ a: 1 }, { a: 1, b: 2 })).toBe(false);
    expect(sameConfig({ a: [1, 2] }, { a: [2, 1] })).toBe(false);
  });

  it("treats an undefined value as absent, as JSON does", () => {
    expect(sameConfig({ a: 1, flags: undefined }, { a: 1 })).toBe(true);
  });
});
