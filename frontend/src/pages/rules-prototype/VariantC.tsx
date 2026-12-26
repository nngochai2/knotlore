/** PROTOTYPE (throwaway) · Variant C, "Readable summary": the config is
 * written out as sentences saying what Knotlore will do. Each value is a
 * chip; clicking it opens a small editor with the explanation beside the
 * text. No form at all until you click something. */
import { useState } from "react";

import { SOURCE_NAMES, ruleLines, show, type Field } from "./catalogue";
import { DraftState, SimpleEditor, get, useDraft, type VariantProps } from "./shared";

export const nameC = "Readable summary";

const SENTENCES: Record<string, { lead: string; path: string }[]> = {
  azure_devops: [
    { lead: "Read work items from", path: "area_paths" },
    { lead: "Find requirement IDs that look like", path: "requirement_id.pattern" },
    { lead: "and write them as", path: "requirement_id.format" },
    { lead: "Link changesets to code under", path: "code_roots" },
    { lead: "Sign in using", path: "auth" },
  ],
  obsidian: [
    { lead: "Read the notes in", path: "include_folders" },
    { lead: "Treat notes in", path: "main_folder" },
    { lead: "as your main notes, and notes in", path: "tags_folder" },
    { lead: "as tags. Give notes a type by folder:", path: "subfolder_type_map" },
  ],
  docx: [
    { lead: "Read each table row whose ID looks like", path: "id_pattern" },
    { lead: "as a", path: "node_label" },
    { lead: "titled by its", path: "title_from" },
  ],
};

export function VariantC({ config }: VariantProps) {
  const { draft, fields, update } = useDraft(config);
  const [editing, setEditing] = useState<string | null>(null);
  const byPath = new Map(fields.map((f) => [f.path.join("."), f]));
  const sentences = SENTENCES[config.source_type] ?? [];
  const inSentences = new Set(sentences.map((s) => s.path));
  const rest = fields.filter((f) => !inSentences.has(f.path.join(".")) && f.path[0] !== "name");
  const current = editing ? byPath.get(editing) : undefined;

  const chip = (f: Field) => (
    <button
      type="button"
      onClick={() => setEditing(f.path.join("."))}
      className={`mx-1 rounded-md border px-1.5 py-0.5 font-medium ${
        editing === f.path.join(".")
          ? "border-[var(--accent)] bg-[var(--accent-soft)] text-[var(--accent-ink)]"
          : "border-[var(--border)] bg-[var(--surface-2)] hover:border-[var(--accent)]"
      }`}
    >
      {show(f, get(draft, f.path))}
    </button>
  );

  return (
    <div className="grid grid-cols-[1fr_20rem] gap-8 py-8">
      <article className="leading-9">
        <p className="text-xs font-semibold tracking-wide text-[var(--ink-faint)] uppercase">{SOURCE_NAMES[config.source_type]}</p>
        <h1 className="mb-4 text-2xl font-semibold">{config.title}</h1>
        <p className="text-lg">
          Knotlore will{" "}
          {sentences.map((s) => {
            const f = byPath.get(s.path);
            return (
              <span key={s.path}>
                {s.lead.charAt(0).toLowerCase() + s.lead.slice(1)} {f && chip(f)}
                {". "}
              </span>
            );
          })}
        </p>

        <h2 className="mt-8 mb-2 text-sm font-semibold text-[var(--ink-muted)]">It will also</h2>
        <ul className="space-y-1 text-sm leading-6">
          {rest.map((f) => {
            const lines = f.kind === "rules" || f.kind === "map" ? ruleLines(f, get(draft, f.path)) : [];
            return (
              <li key={f.path.join(".")}>
                <span className="text-[var(--ink-muted)]">{f.label}:</span> {chip(f)}
                {lines.length > 1 && <span className="text-xs text-[var(--ink-faint)]">({lines.length} entries)</span>}
              </li>
            );
          })}
        </ul>
        <DraftState draft={draft} />
      </article>

      <aside className="sticky top-20 h-fit rounded-lg border border-[var(--border)] bg-[var(--surface)] p-4">
        {!current && <p className="text-sm text-[var(--ink-muted)]">Click any highlighted value to change it. Each one says what it does here.</p>}
        {current && (
          <div>
            <p className="mb-1 text-sm font-semibold">{current.label}</p>
            <p className="mb-3 text-xs text-[var(--ink-muted)]">{current.help}</p>
            {current.kind === "rules" || current.kind === "map" ? (
              <ul className="space-y-1 text-xs">
                {ruleLines(current, get(draft, current.path)).map((line) => (
                  <li key={line} className="rounded bg-[var(--surface-2)] px-2 py-1">{line}</li>
                ))}
              </ul>
            ) : (
              <SimpleEditor field={current} value={get(draft, current.path)} onChange={(v) => update(current, v)} />
            )}
            {current.example && <p className="mt-2 text-xs text-[var(--ink-faint)]">Example: {current.example}</p>}
            <button type="button" onClick={() => setEditing(null)} className="mt-3 text-xs text-[var(--accent)] underline">
              Done
            </button>
          </div>
        )}
      </aside>
    </div>
  );
}
