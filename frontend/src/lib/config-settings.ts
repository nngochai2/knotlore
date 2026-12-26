/** A config as the Rules page shows it (#155, ADR-0042): the *settings* its
 * JSON Schema annotates, as guided questions and a readable summary.
 *
 * A setting is a property of the schema, or, under an `x-group` object, one
 * of that object's properties; its key is its dotted path. All wording comes
 * from the schema: `title`, `description`, `x-question`, `x-example`,
 * `x-default-text`, `x-value-text`, the `x-line` a rule reads as and the `x-summary`
 * sentences. `x-essential` settings are the questions, in `x-order`.
 *
 * `settingEntry` and `ruleEntries` give the slice of the schema one editor
 * works on: `read` takes its form data out of the whole config; `write` puts
 * edited form data back and returns a new config, never mutating the old. */
import { readPattern } from "@/lib/pattern-reading";
import { newRuleId, RULE_LISTS, type RuleList } from "@/lib/rule-ids";

export { type RuleList };

export type JsonSchema = {
  type?: string;
  properties?: Record<string, JsonSchema>;
  required?: string[];
  items?: JsonSchema;
  [keyword: string]: unknown;
};

export type ConfigData = Record<string, unknown>;

export type Setting = {
  /** The dotted path, such as `requirement_id.pattern`. */
  key: string;
  path: string[];
  title: string;
  help: string;
  example?: string;
  question?: string;
  defaultText?: string;
  essential: boolean;
  required: boolean;
  schema: JsonSchema;
};

/** What one editor edits: a setting, or one rule in a rule list. */
export type FormEntry = {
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

function ruleKey(list: string, id: string): string {
  return `${list}/${id}`;
}

type Rule = { id: string; name?: string } & ConfigData;

const text = (value: unknown) => (typeof value === "string" ? value : undefined);

function toSetting(path: string[], property: JsonSchema, required: boolean): Setting {
  const key = path.join(".");
  return {
    key,
    path,
    title: text(property.title) ?? humanize(path[path.length - 1]!),
    help: text(property.description) ?? "",
    example: text(property["x-example"]),
    question: text(property["x-question"]),
    defaultText: text(property["x-default-text"]),
    essential: property["x-essential"] === true,
    required,
    schema: property,
  };
}

/** The schema's settings, in its `x-order` (else as declared). */
export function settingsOf(schema: JsonSchema, prefix: string[] = []): Setting[] {
  const required = new Set(schema.required ?? []);
  const settings = Object.entries(schema.properties ?? {}).flatMap(([name, property]) =>
    property["x-group"]
      ? settingsOf(property, [...prefix, name])
      : [toSetting([...prefix, name], property, required.has(name))],
  );
  const order = schema["x-order"] as string[] | undefined;
  if (!order) return settings;
  const at = (s: Setting) => (order.indexOf(s.key) + 1 || order.length + 1);
  return settings.sort((a, b) => at(a) - at(b));
}

export function essentialSettings(schema: JsonSchema): Setting[] {
  return settingsOf(schema).filter((s) => s.essential);
}

/** A guided question's number, or the summary. */
export type Step = number | "summary";

/** A new config is asked about; an existing one opens on its summary. */
export function initialStep(isNew: boolean): Step {
  return isNew ? 0 : "summary";
}

/** The `x-summary` sentences, with each `{path}` replaced by its setting. */
export function summarySentences(schema: JsonSchema): (string | Setting)[][] {
  const byKey = new Map(settingsOf(schema).map((s) => [s.key, s]));
  return ((schema["x-summary"] as string[] | undefined) ?? []).map((sentence) =>
    sentence
      .split(/\{([^}]+)\}/)
      .map((part, i) => (i % 2 ? (byKey.get(part) ?? part) : part))
      .filter((part) => part !== ""),
  );
}

/** The settings the sentences don't say: "It will also…". */
export function restSettings(schema: JsonSchema): Setting[] {
  const said = new Set(
    summarySentences(schema).flatMap((parts) => parts.flatMap((p) => (typeof p === "string" ? [] : [p.key]))),
  );
  return settingsOf(schema).filter((s) => !said.has(s.key));
}

export function valueAt(data: ConfigData, path: string[]): unknown {
  return path.reduce<unknown>(
    (value, key) => (value !== null && typeof value === "object" ? (value as ConfigData)[key] : undefined),
    data,
  );
}

function isSet(value: unknown): boolean {
  if (value === undefined || value === null || value === "") return false;
  if (Array.isArray(value)) return value.length > 0;
  if (typeof value === "object") return Object.keys(value).length > 0;
  return true;
}

/** A schema constant like BUSINESS_TERM as words: "Business term". */
function words(constant: string): string {
  return /^[A-Z][A-Z0-9_]*$/.test(constant) ? humanize(constant.toLowerCase()) : constant;
}

function plain(value: unknown): string {
  if (typeof value === "boolean") return value ? "On" : "Off";
  if (Array.isArray(value)) return value.map(plain).join(", ");
  return String(value);
}

/** A rule or map entry as the schema's `x-line` says it. */
export type ValueLine = {
  /** What clicking it edits: the rule's key, else the setting's. */
  key: string;
  text: string;
  /** The rule's pattern as written, when the line reads it. */
  pattern?: string;
};

function fill(line: string, values: Record<string, string>): string {
  return line.replace(/\{(\w+)(:lower)?\}/g, (_, name: string, lower?: string) =>
    lower ? (values[name] ?? "").toLowerCase() : (values[name] ?? ""),
  );
}

/** One line per rule or map entry; none for other settings. */
export function valueLines(setting: Setting, data: ConfigData): ValueLine[] {
  const line = text(setting.schema["x-line"]);
  const value = valueAt(data, setting.path);
  if (line === undefined || value === null || typeof value !== "object") return [];

  if (Array.isArray(value)) {
    return (value as ConfigData[]).map((item) => {
      const pattern = text(item.pattern);
      const key = typeof item.id === "string" ? ruleKey(setting.key, item.id) : setting.key;
      if (pattern === "") return { key, text: "New rule, not filled in yet" };
      const values = Object.fromEntries(Object.entries(item).map(([k, v]) => [k, plain(v)]));
      if (pattern !== undefined) values.pattern = readPattern(pattern) ?? pattern;
      return {
        key,
        text: fill(line, values),
        ...(pattern ? { pattern } : {}),
      };
    });
  }
  return Object.entries(value).map(([key, v]) => ({
    key: setting.key,
    // Where the value is a list of words, the key is the type they hint.
    text: fill(line, Array.isArray(v) ? { key: words(key), value: v.join(", ") } : { key, value: words(String(v)) }),
  }));
}

/** An object's fields, labelled with their titles. */
function objectText(schema: JsonSchema, value: ConfigData): string {
  // Values the schema takes from a list of types are worded.
  const isType = (property?: JsonSchema) => Boolean(property?.["x-choices"] ?? property?.items?.enum);
  return Object.entries(value)
    .map(([key, v]) => {
      const property = schema.properties?.[key];
      const worded = isType(property) || isType(schema.additionalProperties as JsonSchema | undefined);
      const inner =
        v !== null && typeof v === "object" && !Array.isArray(v)
          ? objectText(property ?? {}, v as ConfigData)
          : worded
            ? plain(Array.isArray(v) ? v.map((item) => words(String(item))) : words(String(v)))
            : plain(v);
      return `${text(property?.title) ?? key}: ${inner}`;
    })
    .join(" · ");
}

/** A setting's value as short readable text; `text` is null when unset. */
export function shownValue(setting: Setting, data: ConfigData): { text: string | null; pattern?: string } {
  const value = valueAt(data, setting.path);
  // An emptied list with a default isn't the default: it is nothing at all.
  if (Array.isArray(value) && value.length === 0 && setting.schema.default !== undefined) return { text: "none" };
  if (!isSet(value)) return { text: null };
  const kind = setting.schema["x-kind"];
  if (kind === "pattern") return { text: readPattern(String(value)) ?? String(value), pattern: String(value) };
  if (kind === "type") return { text: words(String(value)) };
  if (kind === "bytes") {
    const bytes = Number(value);
    const mb = bytes / (1024 * 1024);
    return { text: mb >= 1 ? `${Number(mb.toFixed(1))} MB` : `${bytes} bytes` };
  }
  if (kind === "sign-in") {
    // The variables it names, not the method.
    const { scheme: _scheme, ...names } = value as ConfigData;
    return { text: Object.values(names).join(" and ") };
  }
  const named = (setting.schema["x-value-text"] as Record<string, string> | undefined)?.[String(value)];
  if (named !== undefined) return { text: named };
  const lines = valueLines(setting, data);
  if (lines.length) return { text: lines.map((l) => l.text).join("; ") };
  if (typeof value === "object" && !Array.isArray(value)) return { text: objectText(setting.schema, value as ConfigData) };
  return { text: plain(value) };
}

/** The property as its editor shows it: without the help the editor already
 * shows above the form, and offering the values the schema suggests. */
function editorSchema(property: JsonSchema): JsonSchema {
  const { description: _help, ...rest } = property;
  return offerChoices(rest) as JsonSchema;
}

export function offerChoices(node: unknown): unknown {
  if (Array.isArray(node)) return node.map(offerChoices);
  if (node === null || typeof node !== "object") return node;
  const out = Object.fromEntries(Object.entries(node).map(([k, v]) => [k, k === "enum" ? v : offerChoices(v)]));
  if (out["x-choices"]) out.enum = out["x-choices"];
  if (out["x-key-choices"]) out.propertyNames = { enum: out["x-key-choices"] };
  return out;
}

export function settingEntry(setting: Setting): FormEntry {
  const leaf = setting.path[setting.path.length - 1]!;
  return {
    key: setting.key,
    group: "Setting",
    label: setting.title,
    schema: {
      type: "object",
      properties: { [leaf]: editorSchema(setting.schema) },
      ...(setting.required ? { required: [leaf] } : {}),
    },
    readOnlyFields: [],
    rule: null,
    read: (config) => {
      const value = valueAt(config, setting.path);
      return value === undefined ? {} : { [leaf]: value };
    },
    write: (config, formData) => withValueAt(config, setting.path, formData[leaf]),
  };
}

/** `data` with `value` at `path`, in the same key order; `undefined` removes
 * it, and a group left with nothing goes too. */
function withValueAt(data: ConfigData, path: string[], value: unknown): ConfigData {
  const [key, ...rest] = path as [string, ...string[]];
  let next = value;
  if (rest.length) {
    const inner = withValueAt((data[key] as ConfigData | undefined) ?? {}, rest, value);
    next = Object.keys(inner).length ? inner : undefined;
  }
  const out = { ...data };
  if (next === undefined) delete out[key];
  else out[key] = next;
  return out;
}

/** One entry per rule in the config's rule lists (a docx rule file's). */
export function ruleEntries(data: ConfigData, schema: JsonSchema): FormEntry[] {
  return RULE_LISTS.flatMap(({ list }) =>
    rulesIn(data, list).map((rule): FormEntry => {
      const findIndex = (config: ConfigData) => rulesIn(config, list).findIndex((r) => r.id === rule.id);
      return {
        key: ruleKey(list, rule.id),
        group: text(schema.properties?.[list]?.title) ?? humanize(list),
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
}

/** A validation error's location: a JSON pointer into the config (ajv's
 * `instancePath`, or the backend's slash-joined path), plus the missing
 * property's name for a `required` error at that location. */
export type ErrorLocation = { path: string; missingProperty?: string };

/** The settings and rules these errors are in, so the page can mark them. */
export function settingKeysWithErrors(schema: JsonSchema, data: ConfigData, errors: ErrorLocation[]): Set<string> {
  const settings = settingsOf(schema);
  const keys = new Set<string>();
  for (const { path, missingProperty } of errors) {
    const segments = path.split("/").filter(Boolean);
    if (missingProperty !== undefined) segments.push(missingProperty);
    const [top, index] = segments;
    const rule =
      index !== undefined && RULE_LISTS.some((l) => l.list === top) ? rulesIn(data, top!)[Number(index)] : undefined;
    if (rule) {
      keys.add(ruleKey(top!, rule.id));
      continue;
    }
    // The setting the path is in, or the first one inside a missing group.
    const dotted = segments.join(".");
    const found =
      settings.find((s) => dotted === s.key || dotted.startsWith(`${s.key}.`)) ??
      settings.find((s) => s.key.startsWith(`${dotted}.`));
    if (found) keys.add(found.key);
  }
  return keys;
}

/** A new, blank rule at the end of `list`, with an id no rule in either
 * list has; `key` is its entry's, so the page can open it. */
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
