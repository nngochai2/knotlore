import { ConfirmDialogProvider } from "@/components/confirm-dialog";
/** No raw constant reaches the screen (#155, PR review): every value of the
 * schemas' enums and choices is shown by its plain name, in the summary, the
 * questions, every editor and dropdown, the help text and the suggestions.
 * The config keeps the raw values. */
import { renderToString } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { GuidedQuestions } from "@/components/guided-questions";
import { RulesSummary } from "@/components/rules-summary";
import { SettingEditor } from "@/components/setting-editor";
import { SuggestionsList } from "@/components/suggestions-list";
import {
  essentialSettings,
  ruleEntries,
  settingEntry,
  settingsOf,
  type ConfigData,
  type JsonSchema,
} from "@/lib/config-settings";
import fixture from "@/lib/config-schemas.fixture.json";

type Node = Record<string, unknown>;

/** Every value the schema offers or restricts a setting to. */
function constants(node: unknown, found = new Set<string>()): Set<string> {
  if (node === null || typeof node !== "object") return found;
  for (const [key, value] of Object.entries(node as Node)) {
    if (["enum", "x-choices", "x-key-choices", "x-suggestions"].includes(key)) {
      for (const v of value as string[]) if (v) found.add(v);
    } else constants(value, found);
  }
  return found;
}

/** What a reader sees: the text between the tags. */
const visible = (element: React.ReactElement) =>
  renderToString(element)
    .replaceAll("<!-- -->", "")
    .replace(/<[^>]*>/g, "  ");

const schemas = Object.fromEntries(
  Object.entries(fixture).map(([type, f]) => [type, f.schema as unknown as JsonSchema]),
);
const all = constants(schemas);
const raw = (text: string) => [...all].filter((c) => new RegExp(`(?<![\\w])${c}(?![\\w])`).test(text));

const entities = [...constants(schemas.obsidian!.properties!.subfolder_type_map)];
const relationships = [...constants(schemas.obsidian!.properties!.rel_keywords)];

/** Each source type's default rules, using every offered value. */
const configs: Record<string, ConfigData> = {
  obsidian: {
    ...fixture.obsidian.template,
    subfolder_type_map: Object.fromEntries(entities.map((t, i) => [`folder ${i}`, t])),
    type_signals: Object.fromEntries(entities.map((t) => [t, ["word"]])),
    rel_keywords: Object.fromEntries(relationships.map((t, i) => [`phrase ${i}`, t])),
    frontmatter: { type_key: "kind", type_map: { adr: "DECISION" }, property_keys: ["owner"] },
  },
  docx: {
    ...fixture.docx.template,
    named_extractions: [
      { id: "ne-a", name: "views", pattern: "v", transform: "uppercase", filter: "no_spaces" },
      { id: "ne-b", name: "fields", pattern: "f", transform: "lowercase", flags: "IGNORECASE" },
    ],
    context: {
      prose_extraction: {
        id: "pe-a",
        enabled: true,
        target_entity_types: ["TASK"],
        target_relationship_types: ["DEPENDS_ON"],
      },
    },
  },
  azure_devops: {
    ...fixture.azure_devops.template,
    auth: { username_env: "ADO_USERNAME", password_env: "ADO_PASSWORD", scheme: "ntlm" },
  },
};

const nothing = () => {};

describe.each(Object.keys(configs))("the %s Rules editor", (type) => {
  const schema = schemas[type]!;
  const data = configs[type]!;

  it("shows no raw value in the summary", () => {
    const summary = (
      <ConfirmDialogProvider><RulesSummary onChange={() => {}} schema={schema} data={data} openKey={null} errorKeys={new Set()} onOpen={nothing} onAddRule={nothing} /></ConfirmDialogProvider>
    );
    expect(raw(visible(summary))).toEqual([]);
  });

  it("shows no raw value in a question", () => {
    const questions = essentialSettings(schema);
    for (let step = 0; step < questions.length; step++) {
      const screen = (
        <GuidedQuestions questions={questions} step={step} onStep={nothing} errorKeys={new Set()} data={data} onChange={nothing} />
      );
      expect(raw(visible(screen))).toEqual([]);
    }
  });

  it("shows no raw value in any editor or dropdown", () => {
    for (const setting of settingsOf(schema)) {
      const editor = <SettingEditor entry={settingEntry(setting, data)} setting={setting} data={data} onChange={nothing} />;
      expect([setting.key, raw(visible(editor))]).toEqual([setting.key, []]);
      expect(visible(editor)).not.toContain("Unsupported field schema");
    }
    for (const entry of ruleEntries(data, schema)) {
      const editor = <SettingEditor entry={entry} data={data} onChange={nothing} />;
      expect([entry.key, raw(visible(editor))]).toEqual([entry.key, []]);
    }
  });
});

describe("the suggestions beside a draft", () => {
  it("names types plainly", () => {
    const list = (
      <SuggestionsList drafted={{}}
        schema={schemas.obsidian!}
        suggestions={[
          {
            id: "a",
            label: "## References → REFERENCES",
            evidence: "heading `## References`: 9 of 10 notes → REFERENCES",
            sample_count: 0, samples: [], prefixes: [], doubt: "", likely: true, applied: true,
            path: ["rel_keywords", "references"],
            value: "REFERENCES",
          },
          {
            id: "b",
            label: "“builds on” → DEPENDS_ON",
            evidence: "`adr/`: 3 notes → DECISION",
            sample_count: 0, samples: [], prefixes: [], doubt: "", likely: true, applied: false,
            path: ["rel_keywords", "builds on"],
            value: "DEPENDS_ON",
          },
        ]}
        unmapped={[]}
        notice={null}
        draft={{}}
        onChange={nothing}
      />
    );
    expect(raw(visible(list))).toEqual([]);
    expect(visible(list)).toContain("depends on");
  });
});
