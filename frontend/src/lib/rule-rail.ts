/** The Rules page's left rail (#11, ADR-0042): what a config breaks into,
 * and for each entry the slice of the config's JSON Schema its slide-over
 * form edits.
 *
 * A docx rule file lists its file settings, then each category signal and
 * named extraction by `name`. Obsidian and Azure DevOps configs have no
 * rule lists, so they list one entry per top-level setting.
 *
 * `read` takes an entry's form data out of the whole config; `write` puts
 * edited form data back and returns a new config, never mutating the old. */
import { newRuleId, RULE_LISTS, type RuleList } from "@/lib/rule-ids";

export { RULE_LISTS, type RuleList };

export type JsonSchema = {
  type?: string;
  properties?: Record<string, JsonSchema>;
  required?: string[];
  items?: JsonSchema;
  [keyword: string]: unknown;
};

export type ConfigData = Record<string, unknown>;

export type RailEntry = {
  /** Stable across renames: rules are keyed by their id (ADR-0005). */
  key: string;
  group: string;
  label: string;
  schema: JsonSchema;
  readOnlyFields: string[];
  /** Which rule this entry edits; `null` for settings. */
  rule: { list: RuleList; id: string } | null;
  read: (data: ConfigData) => ConfigData;
  write: (data: ConfigData, formData: ConfigData) => ConfigData;
};

const SETTINGS_KEY = "settings";

function ruleKey(list: string, id: string): string {
  return `${list}/${id}`;
}

type Rule = { id: string; name?: string } & ConfigData;

export function railEntries(sourceType: string, data: ConfigData, schema: JsonSchema): RailEntry[] {
  return sourceType === "docx" ? docxEntries(data, schema) : settingEntries(schema);
}

function docxEntries(data: ConfigData, schema: JsonSchema): RailEntry[] {
  const listNames = new Set<string>(RULE_LISTS.map((l) => l.list));
  const settingsSchema: JsonSchema = {
    ...schema,
    properties: Object.fromEntries(Object.entries(schema.properties ?? {}).filter(([k]) => !listNames.has(k))),
    required: (schema.required ?? []).filter((k) => !listNames.has(k)),
  };

  const settings: RailEntry = {
    key: SETTINGS_KEY,
    group: "File",
    label: "File settings",
    schema: settingsSchema,
    readOnlyFields: [],
    rule: null,
    read: (config) => Object.fromEntries(Object.entries(config).filter(([k]) => !listNames.has(k))),
    write: (config, formData) => {
      // In the config's own key order, so a save doesn't shuffle the file;
      // settings the form added go last, settings it cleared go.
      const next: ConfigData = {};
      for (const [k, value] of Object.entries(config)) {
        if (listNames.has(k)) next[k] = value;
        else if (formData[k] !== undefined) next[k] = formData[k];
      }
      for (const [k, value] of Object.entries(formData)) if (!(k in next) && value !== undefined) next[k] = value;
      return next;
    },
  };

  const rules = RULE_LISTS.flatMap(({ list, group }) =>
    rulesIn(data, list).map((rule): RailEntry => {
      const findIndex = (config: ConfigData) => rulesIn(config, list).findIndex((r) => r.id === rule.id);
      return {
        key: ruleKey(list, rule.id),
        group,
        label: rule.name || rule.id,
        schema: schema.properties?.[list]?.items ?? {},
        readOnlyFields: ["id"],
        rule: { list, id: rule.id },
        read: (config) => ({ ...rulesIn(config, list)[findIndex(config)] }),
        write: (config, formData) => {
          const index = findIndex(config);
          if (index === -1) return config; // deleted meanwhile: nothing to write
          const next = [...rulesIn(config, list)];
          next[index] = { ...formData, id: rule.id } as Rule;
          return { ...config, [list]: next };
        },
      };
    }),
  );

  return [settings, ...rules];
}

function settingEntries(schema: JsonSchema): RailEntry[] {
  const required = new Set(schema.required ?? []);
  return Object.entries(schema.properties ?? {}).map(([key, property]) => ({
    key,
    group: "Settings",
    label: typeof property.title === "string" ? property.title : humanize(key),
    schema: {
      type: "object",
      properties: { [key]: property },
      ...(required.has(key) ? { required: [key] } : {}),
    },
    readOnlyFields: [],
    rule: null,
    read: (config) => (key in config ? { [key]: config[key] } : {}),
    write: (config, formData) => {
      const next: ConfigData = { ...config };
      delete next[key];
      if (formData[key] !== undefined) next[key] = formData[key];
      return next;
    },
  }));
}

/** A validation error's location: a JSON pointer into the config (ajv's
 * `instancePath`, or the backend's slash-joined path), plus the missing
 * property's name for a `required` error at that location. */
export type ErrorLocation = { path: string; missingProperty?: string };

/** The rail entries whose forms show these errors, so the rail can mark
 * them. In a docx rule file, an error inside one rule belongs to that rule;
 * every other error belongs to its file settings. */
export function entryKeysWithErrors(sourceType: string, data: ConfigData, errors: ErrorLocation[]): Set<string> {
  const keys = new Set<string>();
  for (const { path, missingProperty } of errors) {
    const segments = path.split("/").filter(Boolean);
    if (missingProperty !== undefined) segments.push(missingProperty);
    const [top, index] = segments;
    if (sourceType !== "docx") {
      if (top !== undefined) keys.add(top);
      continue;
    }
    const rule = index !== undefined && top !== undefined ? rulesIn(data, top)[Number(index)] : undefined;
    keys.add(rule ? ruleKey(top!, rule.id) : SETTINGS_KEY);
  }
  return keys;
}

/** A new, blank rule at the end of `list`, with an id no rule in either
 * list has; `key` is its rail entry, so the page can open it. */
export function addRule(
  data: ConfigData,
  list: RuleList,
  random?: () => number,
): { data: ConfigData; key: string } {
  const taken = new Set(RULE_LISTS.flatMap((l) => rulesIn(data, l.list).map((r) => r.id)));
  const id = newRuleId(list, taken, random);
  return { data: { ...data, [list]: [...rulesIn(data, list), { id, name: "", pattern: "" }] }, key: ruleKey(list, id) };
}

export function deleteRule(data: ConfigData, list: RuleList, id: string): ConfigData {
  return { ...data, [list]: rulesIn(data, list).filter((r) => r.id !== id) };
}

export function rulesIn(data: ConfigData, list: string): Rule[] {
  const value = data[list];
  return Array.isArray(value) ? (value as Rule[]) : [];
}

/** Whether two configs hold the same values, whatever their key order:
 * the page's "unsaved changes" check. */
export function sameConfig(a: unknown, b: unknown): boolean {
  return canonical(a) === canonical(b);
}

function canonical(value: unknown): string {
  if (Array.isArray(value)) return `[${value.map(canonical).join(",")}]`;
  if (value !== null && typeof value === "object") {
    // An undefined value is no value: JSON drops it on the way to the backend.
    const entries = Object.entries(value as Record<string, unknown>)
      .filter(([, v]) => v !== undefined)
      .sort(([x], [y]) => (x < y ? -1 : x > y ? 1 : 0));
    return `{${entries.map(([k, v]) => `${JSON.stringify(k)}:${canonical(v)}`).join(",")}}`;
  }
  return JSON.stringify(value) ?? "undefined";
}

function humanize(key: string): string {
  const words = key.replace(/_/g, " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}
