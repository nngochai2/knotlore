import { describe, expect, it } from "vitest";

import {
  addRule,
  deleteRule,
  essentialSettings,
  initialStep,
  restSettings,
  ruleEntries,
  sameConfig,
  settingEntry,
  settingKeysWithErrors,
  settingsOf,
  shownValue,
  summarySentences,
  valueLines,
  type ConfigData,
  type JsonSchema,
} from "@/lib/config-settings";
import fixture from "@/lib/config-schemas.fixture.json";
import { configErrors } from "@/lib/form-schema";

const real = fixture as unknown as Record<string, { schema: JsonSchema; template: ConfigData }>;
const azure = real.azure_devops!;
const obsidian = real.obsidian!;
const docx = real.docx!;

const setting = (schema: JsonSchema, key: string) => settingsOf(schema).find((s) => s.key === key)!;

const docxData = {
  name: "BR",
  node_label: "REQUIREMENT",
  id_pattern: "^BR-\\d+$",
  category_signals: [{ id: "cs-sql", name: "SQLView", pattern: "view" }],
  named_extractions: [{ id: "ne-views", name: "views", pattern: "v" }],
};

describe("the guided questions", () => {
  it.each([
    ["docx", ["name", "id_pattern", "node_label", "title_from"]],
    ["obsidian", ["name", "include_folders", "main_folder", "tags_folder", "subfolder_type_map"]],
    ["azure_devops", ["name", "area_paths", "requirement_id.pattern", "code_roots", "auth"]],
  ])("asks the essential settings the %s schema annotates, in its order", (sourceType, keys) => {
    const questions = essentialSettings(real[sourceType]!.schema);
    expect(questions.map((q) => q.key)).toEqual(keys);
    expect(questions.every((q) => q.question)).toBe(true);
  });

  it("follows the annotations, not the source type", () => {
    const schema: JsonSchema = {
      type: "object",
      "x-order": ["b", "a"],
      properties: {
        a: { type: "string", title: "A", "x-essential": false },
        b: { type: "string", title: "B", "x-essential": true, "x-question": "Which B?" },
      },
    };
    expect(essentialSettings(schema).map((s) => s.question)).toEqual(["Which B?"]);
  });

  it("starts a new config on question 1 and an existing one on the summary", () => {
    expect(initialStep(true)).toBe(0);
    expect(initialStep(false)).toBe("summary");
  });
});

describe("the summary", () => {
  it("writes sentences with a setting in each gap", () => {
    const [, read] = summarySentences(azure.schema);
    expect(read!.map((part) => (typeof part === "string" ? part : part.key))).toEqual([
      "Knotlore will read work items from ",
      "area_paths",
      ".",
    ]);
  });

  it("lists every other setting under it", () => {
    expect(restSettings(azure.schema).map((s) => s.key)).toEqual([
      "requirement_id.flags",
      "wiql_where",
      "diff_globs",
      "diff_code_root",
      "max_attachment_bytes",
      "verify_tls",
      "ca_bundle",
      "fields",
    ]);
  });

  it("says a setting is using the default until it is changed", () => {
    const flags = setting(azure.schema, "max_attachment_bytes");
    expect(shownValue(flags, {}).text).toBeNull();
    expect(flags.defaultText).toBe("5 MB");
    expect(shownValue(flags, { max_attachment_bytes: 1048576 }).text).toBe("1 MB");
  });

  it.each([
    ["area_paths", { area_paths: ["Sample\\Billing", "Sample\\Web"] }, "Sample\\Billing, Sample\\Web"],
    ["requirement_id.pattern", { requirement_id: { pattern: "\\bBR[-\\s]?(\\d+)\\b" } }, "BR-123"],
    ["code_roots", { code_roots: [{ name: "main", prefixes: ["$/Sample/Main/"] }] }, "main: $/Sample/Main/"],
    ["auth", { auth: { username_env: "ADO_USERNAME", password_env: "ADO_PASSWORD", scheme: "ntlm" } }, "ADO_USERNAME and ADO_PASSWORD"],
    ["verify_tls", { verify_tls: false }, "Off"],
    ["auth", { auth: { scheme: "ntlm" } }, null],
    ["auth", { auth: { username_env: "ADO_USERNAME", password_env: "" } }, "ADO_USERNAME"],
    ["requirement_id.flags", { requirement_id: { flags: "IGNORECASE" } }, "ignore upper and lower case"],
    ["fields", { fields: { description: ["Custom.Text"] } }, "Description: Custom.Text"],
  ])("shows %s as words", (key, data, text) => {
    expect(shownValue(setting(azure.schema, key), data as ConfigData).text).toBe(text);
  });

  it("shows a pattern it can't read as it is written", () => {
    const value = shownValue(setting(azure.schema, "requirement_id.pattern"), { requirement_id: { pattern: "(?<=#)x" } });
    expect(value).toEqual({ text: "(?<=#)x", pattern: "(?<=#)x" });
  });

  it("reads rules as sentences, with the pattern kept beside", () => {
    const signals = setting(docx.schema, "category_signals");
    expect(valueLines(signals, docx.template)[0]).toEqual({
      key: "category_signals/cs-integration",
      text: "Mentions “api or interface or integration” → category Integration",
      pattern: "\\bapi\\b|\\binterface\\b|\\bintegration\\b",
    });
    expect(valueLines(setting(docx.schema, "named_extractions"), docx.template)[0]!.text).toBe(
      "Collects terms: text like “\"…\"”",
    );
  });

  it("reads maps as sentences", () => {
    const lines = (key: string) => valueLines(setting(obsidian.schema, key), obsidian.template).map((l) => l.text);
    expect(lines("rel_keywords")[0]).toBe("“depends on [[…]]” → depends on");
    expect(lines("type_signals")[0]).toBe("bug, fix, ticket, todo → Task");
    const data = { type_signals: { NOTE: ["NOTE"] } };
    expect(valueLines(setting(obsidian.schema, "type_signals"), data)[0]!.text).toBe("NOTE → Note");
    expect(valueLines(setting(obsidian.schema, "subfolder_type_map"), { subfolder_type_map: { adr: "DECISION" } })[0]!.text).toBe(
      "adr/ → Decision",
    );
  });
});

describe("values that could mislead", () => {
  it("says an emptied list is none, not the default: no attachment is read then", () => {
    expect(shownValue(setting(azure.schema, "diff_globs"), { diff_globs: [] }).text).toBe("none");
  });

  it("words the types inside a group", () => {
    const data = { frontmatter: { type_key: "kind", type_map: { adr: "DECISION" } } };
    expect(shownValue(setting(obsidian.schema, "frontmatter"), data).text).toContain("adr: Decision");
  });

  it("says a rule just added is still to be filled in", () => {
    const { data } = addRule(docx.template, "category_signals", () => 0);
    expect(valueLines(setting(docx.schema, "category_signals"), data).at(-1)!.text).toBe("New rule, not filled in yet");
  });

  it("marks a type that isn't one, as saving would refuse it", () => {
    const data = { ...obsidian.template, type_signals: { Taks: ["bug"] } };
    const errors = configErrors(obsidian.schema, data);
    expect([...settingKeysWithErrors(obsidian.schema, data, errors)]).toEqual(["type_signals"]);
  });
});

describe("editing one setting", () => {
  const data = { name: "A", requirement_id: { pattern: "x", format: "BR{}" }, code_roots: [] };

  it("edits just that path", () => {
    const pattern = settingEntry(setting(azure.schema, "requirement_id.pattern"));
    expect(pattern.read(data)).toEqual({ pattern: "x" });
    expect(pattern.write(data, { pattern: "y" })).toEqual({ ...data, requirement_id: { pattern: "y", format: "BR{}" } });
    expect(data.requirement_id.pattern).toBe("x"); // not mutated
  });

  it("keeps the config's key order, so a save doesn't shuffle the file", () => {
    const name = settingEntry(setting(azure.schema, "name"));
    expect(Object.keys(name.write(data, { name: "B" }))).toEqual(Object.keys(data));
  });

  it("drops an optional setting the form cleared, and a group left empty", () => {
    const format = settingEntry(setting(azure.schema, "requirement_id.format"));
    expect(format.write(data, {})).toEqual({ ...data, requirement_id: { pattern: "x" } });
    const only = settingEntry(setting(azure.schema, "requirement_id.flags"));
    expect(only.write({ requirement_id: { flags: "i" } }, {})).toEqual({});
  });

  it("changes the config only while it differs from the saved one", () => {
    const name = settingEntry(setting(azure.schema, "name"));
    const edited = name.write(data, { name: "B" });
    expect(sameConfig(edited, data)).toBe(false);
    expect(sameConfig(name.write(edited, { name: "A" }), data)).toBe(true);
  });

  it("offers the schema's types without the help being repeated in the form", () => {
    const types = settingEntry(setting(obsidian.schema, "subfolder_type_map"));
    const property = types.schema.properties!.subfolder_type_map!;
    expect(property.description).toBeUndefined();
    expect((property.additionalProperties as JsonSchema).oneOf).toContainEqual({ const: "DECISION", title: "Decision" });
  });
});

describe("picking values by their plain names", () => {
  const signals = () => setting(obsidian.schema, "type_signals");

  it("has a field per type for the words that hint it, saved under the constant", () => {
    const data = { name: "v", type_signals: { TASK: ["bug"], BUSINESS_TERM: ["term"] } };
    const entry = settingEntry(signals(), data);
    expect(entry.schema.properties!.type_signals!.properties!.BUSINESS_TERM!.title).toBe("Business term");
    // The form reports every type, in the schema's order.
    const written = entry.write(data, {
      type_signals: { ARCHITECTURE: [], BUSINESS_TERM: ["term"], TASK: ["bug", "fix"], RULE: ["must"] },
    });
    expect(Object.entries(written.type_signals as object)).toEqual([
      ["TASK", ["bug", "fix"]],
      ["BUSINESS_TERM", ["term"]],
      ["RULE", ["must"]],
    ]);
  });

  it("keeps a value that was only suggested pickable", () => {
    const entry = settingEntry(setting(docx.schema, "title_from"), { title_from: "heading" });
    expect(entry.schema.properties!.title_from!.oneOf).toContainEqual({ const: "heading", title: "heading" });
    expect(configErrors(docx.schema, { ...docx.template, title_from: "heading" })).toEqual([]);
  });
});

describe("editing one rule", () => {
  const signals = () => ruleEntries(docx.template, docx.schema);

  it("has an entry per rule, with its id read-only", () => {
    expect(signals().map((e) => [e.group, e.label])).toEqual([
      ["Categories", "Integration"],
      ["Categories", "Reporting"],
      ["Things to collect", "terms"],
    ]);
    expect(signals()[0]!.readOnlyFields).toEqual(["id"]);
  });

  it("keeps the rule's id even if the form data carries another", () => {
    const [first] = signals();
    const written = first!.write(docx.template, { id: "cs-changed", name: "API", pattern: "api" });
    expect((written.category_signals as object[])[0]).toEqual({ id: "cs-integration", name: "API", pattern: "api" });
    expect(written.named_extractions).toBe(docx.template.named_extractions);
  });

  it("leaves the config alone when the rule being written is gone", () => {
    const [first] = signals();
    const without = deleteRule(docx.template, "category_signals", "cs-integration");
    expect(first!.write(without, { id: "cs-integration", name: "x", pattern: "y" })).toBe(without);
  });

  it("labels a rule with no name yet by its id", () => {
    const data = { category_signals: [{ id: "cs-new", name: "", pattern: "" }] };
    expect(ruleEntries(data, docx.schema)[0]!.label).toBe("cs-new");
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

describe("settingKeysWithErrors", () => {
  it("maps a rule's error to that rule, and a missing setting to it", () => {
    const keys = settingKeysWithErrors(docx.schema, docxData, [
      { path: "/named_extractions/0/pattern" },
      { path: "", missingProperty: "node_label" },
      { path: "/category_signals" },
    ]);
    expect([...keys].sort()).toEqual(["category_signals", "named_extractions/ne-views", "node_label"]);
  });

  it("maps an error inside a group to its setting, in either path style", () => {
    const keys = settingKeysWithErrors(azure.schema, {}, [
      { path: "/requirement_id/pattern" },
      { path: "code_roots/0/name" },
      { path: "", missingProperty: "requirement_id" },
    ]);
    expect([...keys].sort()).toEqual(["code_roots", "requirement_id.pattern"]);
  });

  it("finds no errors in the default rules", () => {
    for (const { schema, template } of [azure, obsidian, docx]) expect(configErrors(schema, template)).toEqual([]);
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

describe("a docx config with layouts (ADR-0049)", () => {
  const layouts = [
    { id: "ly-ferry", name: "Ferry tables", kind: "table", id_headers: ["Ref"], text_headers: ["Statement", "Wording"] },
    { id: "ly-bare", name: "Bare tables", kind: "table", id_column: 2 },
    { id: "ly-own", name: "Use cases", kind: "table", id_pattern: "^UC-\\d+$", text_column: 3 },
  ];
  const data: ConfigData = { ...docxData, layouts };
  const said = (config: ConfigData) =>
    summarySentences(docx.schema, config).map((parts) =>
      parts.map((p) => (typeof p === "string" ? p : `{${p.key}}`)).join(""),
    );

  it("says it reads with its layouts, and only then", () => {
    expect(said(data)).toEqual([
      "These rules are called {name}.",
      "Knotlore will read your documents with these layouts, trying them in order.",
      "{layouts}",
      "Unless a layout says otherwise, IDs look like {id_pattern}.",
      "Each requirement becomes a {node_label}.",
      "Its title comes from {title_from}.",
    ]);
    expect(said(docxData)[1]).toBe("Knotlore will read each table row whose ID looks like {id_pattern}.");
  });

  it("says each layout in one line", () => {
    const lines = valueLines(setting(docx.schema, "layouts"), data).map((l) => l.text);

    expect(lines[0]).toBe("Ferry tables: table rows, ID under Ref, text under Statement or Wording");
    expect(lines[1]).toBe("Bare tables: table rows, ID in column 2, text in the next cell");
    expect(lines[2]).toMatch(/^Use cases: table rows, ID in column 1, text in column 3, IDs like /);
  });

  it("says a layout of each kind in one line", () => {
    const kinds = [
      { id: "ly-card", name: "Cards", kind: "card", id_labels: ["ID"], text_labels: ["Description", "Statement"] },
      { id: "ly-head", name: "Headings", kind: "heading" },
      { id: "ly-list", name: "Lists", kind: "paragraph", reads_on: false },
      { id: "ly-long", name: "Long lists", kind: "paragraph", reads_on: true },
    ];
    const config = { ...docxData, layouts: kinds };

    expect(valueLines(setting(docx.schema, "layouts"), config).map((l) => l.text)).toEqual([
      "Cards: a table for each requirement, ID beside ID, text beside Description or Statement",
      "Headings: headings that start with an ID, and what is under them",
      "Lists: paragraphs and list items that start with an ID",
      "Long lists: paragraphs and list items that start with an ID, with the paragraphs below",
    ]);
    expect(configErrors(docx.schema, config)).toEqual([]);
  });

  it("lists layouts among the other settings neither with nor without them", () => {
    for (const config of [data, docxData]) {
      expect(restSettings(docx.schema, config).map((s) => s.key)).not.toContain("layouts");
    }
  });

  it("is valid, and keeps the list through an edit of another setting", () => {
    expect(configErrors(docx.schema, data)).toEqual([]);

    const next = settingEntry(setting(docx.schema, "name"), data).write(data, { name: "Renamed" });

    expect(next.layouts).toEqual(layouts);
    expect(sameConfig({ ...next, name: "BR" }, data)).toBe(true);
    expect(addRule(next, "category_signals").data.layouts).toEqual(layouts);
  });
});
