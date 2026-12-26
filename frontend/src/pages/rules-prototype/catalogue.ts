/** PROTOTYPE (throwaway): plain-language names, help and examples for every
 * rule-config setting, and one-line summaries of rules. The wording is part
 * of what the prototype is testing. Never merge into main as-is. */

export type Kind = "text" | "list" | "map" | "toggle" | "number" | "pattern" | "rules" | "group";

export type Field = {
  /** Path into the config data, e.g. ["requirement_id", "pattern"]. */
  path: string[];
  label: string;
  help: string;
  example?: string;
  essential: boolean;
  kind: Kind;
  /** A question for the guided variant. */
  question?: string;
  /** Shown when nothing is set. */
  defaultText?: string;
};

export const SOURCE_NAMES: Record<string, string> = {
  azure_devops: "Azure DevOps project",
  obsidian: "Obsidian vault",
  docx: "Word specs",
};

export const FIELDS: Record<string, Field[]> = {
  azure_devops: [
    { path: ["name"], label: "Config name", help: "What this set of rules is called in Knotlore.", essential: true, kind: "text", question: "What should this config be called?" },
    { path: ["area_paths"], label: "Which areas to read", help: "Only work items under these area paths are read.", example: "Sample\\Billing", essential: true, kind: "list", question: "Which parts of the project should Knotlore read?", defaultText: "The whole project" },
    { path: ["requirement_id", "pattern"], label: "How requirement IDs look", help: "Knotlore finds these IDs in work item titles and text, and links the work item to that requirement.", example: "BR01, BR-12, br 7", essential: true, kind: "pattern", question: "How do requirement IDs look in your work items?" },
    { path: ["code_roots"], label: "Your code folders", help: "TFVC paths that hold your code, so changesets link to the files they changed.", example: "$/Sample/Main/", essential: true, kind: "group", question: "Where does your code live in TFVC?" },
    { path: ["auth"], label: "Sign-in", help: "The names of the server settings that hold your credentials. The values go in backend.env, never here.", example: "ADO_USERNAME and ADO_PASSWORD", essential: true, kind: "group", question: "How should Knotlore sign in?", defaultText: "Not set: only recorded sample data can be read" },
    { path: ["requirement_id", "format"], label: "How IDs are written in the graph", help: "Turns every match into one spelling, so br 1 and BR-01 become the same requirement.", example: "BR{:02d} → BR01", essential: false, kind: "text", defaultText: "As found" },
    { path: ["wiql_where"], label: "Extra filter (WIQL)", help: "A condition added to the work item query, for people who know Azure DevOps queries.", example: "[System.State] <> 'Removed'", essential: false, kind: "text", defaultText: "None" },
    { path: ["diff_globs"], label: "Attachments that count as code changes", help: "Attached files with these names are read as diffs and linked to the files they change.", example: "*.diff, *.patch", essential: false, kind: "list", defaultText: "*.diff, *.patch" },
    { path: ["diff_code_root"], label: "Which code folder attached diffs belong to", help: "Needed only when you have more than one code folder.", essential: false, kind: "text", defaultText: "The only code folder" },
    { path: ["max_attachment_bytes"], label: "Largest attachment to read", help: "Bigger attachments are skipped and reported.", essential: false, kind: "number", defaultText: "5 MB" },
    { path: ["verify_tls"], label: "Check the server's certificate", help: "Turn off only for a test server. Every document then carries a warning.", essential: false, kind: "toggle", defaultText: "On" },
    { path: ["ca_bundle"], label: "Your organisation's certificate", help: "A certificate file, if the server uses one issued inside your organisation.", essential: false, kind: "text", defaultText: "Not needed" },
    { path: ["fields"], label: "Custom field names", help: "Only if your process template renames fields like Title or Description.", essential: false, kind: "map", defaultText: "Standard Agile, Scrum and CMMI names" },
  ],
  obsidian: [
    { path: ["name"], label: "Config name", help: "What this set of rules is called in Knotlore.", essential: true, kind: "text", question: "What should this config be called?" },
    { path: ["include_folders"], label: "Folders to read", help: "Only notes in these folders become part of the graph.", example: "6 - Main Notes, 3 - Tags", essential: true, kind: "list", question: "Which folders hold the notes you want in the graph?" },
    { path: ["main_folder"], label: "Main notes folder", help: "Where your notes live. Its subfolders can set a note's type.", example: "6 - Main Notes", essential: true, kind: "text", question: "Which folder holds your main notes?" },
    { path: ["tags_folder"], label: "Tags folder", help: "Notes here are tags. A note's Tags: line links to them.", example: "3 - Tags", essential: true, kind: "text", question: "Which folder holds your tag notes?" },
    { path: ["subfolder_type_map"], label: "Note types by folder", help: "Notes in these subfolders get this type. Others are plain notes.", example: "architecture → Architecture", essential: true, kind: "map", question: "Do any folders hold one kind of note?", defaultText: "None: every note is a plain note" },
    { path: ["rel_keywords"], label: "Phrases that name a link", help: "When a line says depends on [[Payments]], that link becomes Depends on instead of a plain link.", example: "depends on → Depends on", essential: false, kind: "rules" },
    { path: ["type_signals"], label: "Words that hint a note's type", help: "A note that uses these words often gets this type, if its folder doesn't set one.", example: "bug, fix → Task", essential: false, kind: "rules" },
    { path: ["frontmatter"], label: "Note properties (frontmatter)", help: "Which property sets a note's type, and which properties to keep on the node.", example: "type: adr → Decision", essential: false, kind: "group", defaultText: "Not used" },
  ],
  docx: [
    { path: ["name"], label: "Config name", help: "What this set of rules is called in Knotlore.", essential: true, kind: "text", question: "What should this config be called?" },
    { path: ["id_pattern"], label: "How requirement IDs look", help: "A table row whose first cell matches is read as one requirement.", example: "BR01, BR 2", essential: true, kind: "pattern", question: "How do requirement IDs look in your spec's tables?" },
    { path: ["node_label"], label: "What each row becomes", help: "The type each requirement row gets in the graph.", example: "Requirement", essential: true, kind: "text", question: "What is each row: a requirement, a rule, a decision?" },
    { path: ["title_from"], label: "Where the title comes from", help: "first_line uses the first line of the requirement's text.", example: "first_line", essential: true, kind: "text", question: "Where should each requirement's title come from?" },
    { path: ["category_signals"], label: "Categories", help: "A requirement gets a category when its text matches.", example: "mentions VW_… → SQL view", essential: false, kind: "rules" },
    { path: ["named_extractions"], label: "Things to collect", help: "Values found in a requirement's text are kept as a list on it.", example: "view names, quoted field names", essential: false, kind: "rules" },
    { path: ["id_format"], label: "How IDs are written in the graph", help: "Turns every match into one spelling.", example: "BR{:02d} → BR01", essential: false, kind: "text", defaultText: "As found" },
    { path: ["id_flags"], label: "Ignore upper/lower case in IDs", help: "IGNORECASE matches br01 as well as BR01.", essential: false, kind: "text", defaultText: "Case matters" },
    { path: ["context"], label: "Also read", help: "Whether paragraphs and other tables around requirements are read too.", essential: false, kind: "group", defaultText: "Requirement tables only" },
  ],
};

export function get(data: unknown, path: string[]): unknown {
  let v: unknown = data;
  for (const p of path) v = v && typeof v === "object" ? (v as Record<string, unknown>)[p] : undefined;
  return v;
}

export function set(data: Record<string, unknown>, path: string[], value: unknown): Record<string, unknown> {
  if (path.length === 1) return { ...data, [path[0]]: value };
  const head = (data[path[0]] as Record<string, unknown>) ?? {};
  return { ...data, [path[0]]: set(head, path.slice(1), value) };
}

export function isSet(v: unknown): boolean {
  if (v === undefined || v === null || v === "") return false;
  if (Array.isArray(v)) return v.length > 0;
  if (typeof v === "object") return Object.keys(v as object).length > 0;
  return true;
}

/** A schema constant like BUSINESS_TERM, as words: "Business term". */
export function words(constant: string): string {
  const s = constant.toLowerCase().replace(/_/g, " ");
  return s.charAt(0).toUpperCase() + s.slice(1);
}

/** A rough reading of a regex, for people who don't read regexes. */
export function readPattern(pattern: string): string {
  return pattern
    .replace(/\\b/g, "")
    .replace(/^\^|\$$/g, "")
    .replace(/\(\?:/g, "(")
    .replace(/\[-\\s\]\?/g, "‑ ")
    .replace(/\\s\*|\\s\+|\[\\s\\-\]\?|\\s/g, " ")
    .replace(/\(\\d\+\)|\\d\+/g, "123")
    .replace(/\[A-Z_\]\+/g, "ABC")
    .replace(/\(\[\^"\]\{3,60\}\)/g, "something")
    .replace(/\[dr\]\?/g, "(d/r)")
    .replace(/\|/g, "  or  ")
    .replace(/[()\\]/g, "")
    .replace(/ +/g, " ")
    .trim();
}

/** One line per rule-like entry: what it does, in words. */
export function ruleLines(field: Field, value: unknown): string[] {
  if (Array.isArray(value)) {
    return value.map((r: Record<string, unknown>) => {
      const p = typeof r.pattern === "string" ? readPattern(r.pattern) : "";
      if (field.path[0] === "category_signals") return `Mentions “${p}” → category ${r.name}`;
      if (field.path[0] === "named_extractions") return `Collects ${r.name}: text like “${p}”${r.transform === "uppercase" ? ", in capitals" : ""}`;
      return `${r.name ?? r.id}`;
    });
  }
  if (value && typeof value === "object") {
    return Object.entries(value as Record<string, unknown>).map(([k, v]) => {
      if (field.path[0] === "rel_keywords") return `“${k} [[…]]” → ${words(String(v)).toLowerCase()}`;
      if (field.path[0] === "type_signals") return `${(v as string[]).join(", ")} → ${words(k)}`;
      if (field.path[0] === "subfolder_type_map") return `${k}/ → ${words(String(v))}`;
      return `${k}: ${typeof v === "object" ? JSON.stringify(v) : String(v)}`;
    });
  }
  return [];
}

/** A value as short readable text. */
export function show(field: Field, v: unknown): string {
  if (!isSet(v)) return field.defaultText ?? "Not set";
  if (field.path[0] === "code_roots" && Array.isArray(v))
    return v.map((r: { name: string; prefixes: string[] }) => `${r.name}: ${r.prefixes.join(", ")}`).join(" · ");
  if (field.path[0] === "auth" && typeof v === "object") return Object.values(v as object).join(" and ");
  if (field.kind === "pattern") return `${readPattern(String(v))}  (pattern: ${String(v)})`;
  if (field.kind === "map" || field.kind === "rules") return ruleLines(field, v).join(" · ");
  if (field.path[0] === "node_label") return words(String(v));
  if (Array.isArray(v)) return v.join(", ");
  if (typeof v === "object") return Object.entries(v as object).map(([k, x]) => `${words(k)}: ${String(x)}`).join(" · ");
  if (typeof v === "boolean") return v ? "On" : "Off";
  return String(v);
}
