/** Suggest rules from the user's folder (#153, ADR-0046): what the panel
 * does with `POST /configs/suggest`'s answer.
 *
 * The draft opens unsaved in the Rules editor, named "<Instance name> rules
 * (suggested)". Confident guesses are in it already; uncertain ones are
 * listed unticked, and only a tick puts one in. Nothing is saved until
 * Save, through `POST /configs`. */
import type { ConfigData, ConfigDetail, ConfigSuggestion, Finding, Suggestion } from "@/api/configs";
import { newConfigId } from "@/lib/ingest-config";

/** The source types a folder can be suggested for. */
export const SUGGEST_SOURCES = ["obsidian", "docx"] as const;

export function canSuggest(sourceType: string): boolean {
  return (SUGGEST_SOURCES as readonly string[]).includes(sourceType);
}

/** What the panel opens: the draft as an unsaved config, the guesses and
 * findings beside it, and the folder it previews against. */
export type SuggestedDraft = {
  detail: ConfigDetail;
  suggestions: Suggestion[];
  unmapped: Finding[];
  notice: string | null;
  /** How much of the folder the draft is based on, when not all of it. */
  sample?: { scanned: number; found: number } | null;
  sourcePath: string;
  /** The folder holds uploaded files, and is spoken of as those (#213). */
  uploaded?: boolean;
};

export function suggestedName(instanceName: string): string {
  return `${instanceName.trim() || "Folder"} rules (suggested)`;
}

/** The suggestion as a config not yet saved, under a new id. */
export function suggestedDraft(
  result: ConfigSuggestion,
  {
    instanceName,
    takenIds,
    sourcePath,
    uploaded,
  }: { instanceName: string; takenIds: string[]; sourcePath: string; uploaded?: boolean },
): SuggestedDraft {
  const name = suggestedName(instanceName);
  return {
    detail: {
      id: newConfigId(name, takenIds),
      source_type: result.source_type,
      title: name,
      data: { ...result.draft, name },
      json_schema: result.json_schema,
    },
    suggestions: result.suggestions,
    unmapped: result.unmapped,
    notice: sampledNotice(result, uploaded),
    sample: result.sampled ? { scanned: result.scanned, found: result.found } : null,
    sourcePath,
    uploaded,
  };
}

const DOCUMENTS: Record<string, [string, string]> = {
  obsidian: ["note", "notes"],
  docx: ["Word file", "Word files"],
};

/** Says when only part of the folder was read, or null. */
export function sampledNotice(
  result: Pick<ConfigSuggestion, "sampled" | "scanned" | "found" | "source_type">,
  uploaded = false,
) {
  if (!result.sampled) return null;
  const [one, many] = DOCUMENTS[result.source_type] ?? ["document", "documents"];
  const count = (n: number) => n.toLocaleString("en-US");
  if (uploaded) {
    return (
      `The rules were drafted from ${count(result.scanned)} of your ${count(result.found)} files. ` +
      "The review's counts cover them all."
    );
  }
  return (
    `Only part of your folder was read: ${count(result.scanned)} of ${count(result.found)} ` +
    `${result.found === 1 ? one : many}. The suggestions are based on those.`
  );
}

type Json = unknown;

function sameValue(a: Json, b: Json): boolean {
  return JSON.stringify(a) === JSON.stringify(b);
}

function sameItem(item: Json, value: Json): boolean {
  if (item !== null && typeof item === "object" && value !== null && typeof value === "object" && "id" in value) {
    return (item as { id?: unknown }).id === (value as { id: unknown }).id;
  }
  return sameValue(item, value);
}

function at(data: ConfigData, path: string[]): Json {
  let target: Json = data;
  for (const key of path) {
    if (target === null || typeof target !== "object") return undefined;
    target = (target as Record<string, Json>)[key];
  }
  return target;
}

/** A copy of `data` with `update` applied to the value at `path`. */
function withValue(data: ConfigData, path: string[], update: (current: Json) => Json | undefined): ConfigData {
  const [key, ...rest] = path;
  if (key === undefined) return data;
  const copy: Record<string, Json> = { ...data };
  if (rest.length === 0) {
    const next = update(copy[key]);
    if (next === undefined) delete copy[key];
    else copy[key] = next;
  } else {
    const inner = copy[key];
    copy[key] = withValue(inner !== null && typeof inner === "object" ? (inner as ConfigData) : {}, rest, update);
  }
  return copy;
}

/** Whether the draft has the suggestion: its value at its path, or among
 * the list there. */
export function hasSuggestion(data: ConfigData, suggestion: Suggestion): boolean {
  const current = at(data, suggestion.path);
  if (Array.isArray(current) && !Array.isArray(suggestion.value)) {
    return current.some((item) => sameItem(item, suggestion.value));
  }
  return sameValue(current, suggestion.value);
}

/** Lists a draft may not have yet, and may not hold empty. */
const OPTIONAL_LISTS = new Set(["layouts"]);

/** Ticking a suggestion: its value goes at its path; a list there gains it. */
export function addSuggestion(data: ConfigData, suggestion: Suggestion): ConfigData {
  if (hasSuggestion(data, suggestion)) return data;
  return withValue(data, suggestion.path, (current) => {
    const list = current === undefined && OPTIONAL_LISTS.has(suggestion.path.join(".")) ? [] : current;
    return Array.isArray(list) && !Array.isArray(suggestion.value) ? [...list, suggestion.value] : suggestion.value;
  });
}

/** Unticking it again: the value comes out (a map key goes, a list loses it). */
export function removeSuggestion(data: ConfigData, suggestion: Suggestion): ConfigData {
  if (!hasSuggestion(data, suggestion)) return data;
  return withValue(data, suggestion.path, (current) => {
    if (!Array.isArray(current) || Array.isArray(suggestion.value)) return undefined;
    const left = current.filter((item) => !sameItem(item, suggestion.value));
    return left.length === 0 && OPTIONAL_LISTS.has(suggestion.path.join(".")) ? undefined : left;
  });
}

export const FINDING_GROUPS: { reason: string; title: string }[] = [
  { reason: "no_matching_type", title: "No matching type" },
  { reason: "not_included", title: "Not included" },
  { reason: "not_found", title: "Not found, default kept" },
  { reason: "unsupported", title: "Can't be read this way" },
  { reason: "kept_as_written", title: "IDs kept as written" },
  { reason: "left_as_status", title: "Left as status" },
];

/** The findings by reason, in `FINDING_GROUPS` order, empty groups left out. */
export function groupFindings(findings: Finding[]): { title: string; findings: Finding[] }[] {
  const known = new Set(FINDING_GROUPS.map((g) => g.reason));
  const groups = FINDING_GROUPS.map(({ reason, title }) => ({
    title,
    findings: findings.filter((f) => f.reason === reason),
  }));
  const other = findings.filter((f) => !known.has(f.reason));
  if (other.length) groups.push({ title: "Other", findings: other });
  return groups.filter((g) => g.findings.length > 0);
}

/** Inline code in evidence (`Architecture/`) as parts to render. */
export function evidenceParts(evidence: string): { text: string; code: boolean }[] {
  return evidence
    .split(/(`[^`]*`)/)
    .filter((part) => part !== "")
    .map((part) =>
      part.startsWith("`") && part.endsWith("`") && part.length > 1
        ? { text: part.slice(1, -1), code: true }
        : { text: part, code: false },
    );
}
