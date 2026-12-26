/** PROTOTYPE (throwaway): small pieces the variants share (not the layout). */
import { useState } from "react";

import type { ConfigDetail } from "@/api/configs";
import { FIELDS, get, set, show, type Field } from "./catalogue";

export type VariantProps = { config: ConfigDetail };

export function useDraft(config: ConfigDetail) {
  const [draft, setDraft] = useState<Record<string, unknown>>(config.data as Record<string, unknown>);
  const fields = FIELDS[config.source_type] ?? [];
  const update = (field: Field, value: unknown) => setDraft((d) => set(d, field.path, value));
  return { draft, fields, update };
}

/** An inline editor for simple values; complex ones are shown, not edited. */
export function SimpleEditor({ field, value, onChange }: { field: Field; value: unknown; onChange: (v: unknown) => void }) {
  const box =
    "w-full rounded-md border border-[var(--border)] bg-[var(--surface)] px-2.5 py-1.5 text-sm text-[var(--ink)] placeholder:text-[var(--ink-faint)]";
  if (field.kind === "toggle")
    return (
      <label className="flex items-center gap-2 text-sm">
        <input type="checkbox" checked={value !== false} onChange={(e) => onChange(e.target.checked)} />
        {value !== false ? "On" : "Off"}
      </label>
    );
  if (field.kind === "text" || field.kind === "pattern" || field.kind === "number")
    return (
      <input
        className={box}
        value={value === undefined ? "" : String(value)}
        placeholder={field.defaultText ?? field.example}
        onChange={(e) => onChange(field.kind === "number" ? Number(e.target.value) || undefined : e.target.value || undefined)}
      />
    );
  if (field.kind === "list")
    return (
      <input
        className={box}
        value={Array.isArray(value) ? value.join(", ") : ""}
        placeholder={field.defaultText ?? field.example}
        onChange={(e) => onChange(e.target.value.split(",").map((s) => s.trim()).filter(Boolean))}
      />
    );
  return (
    <p className="rounded-md border border-dashed border-[var(--border)] px-2.5 py-1.5 text-sm text-[var(--ink-muted)]">
      {show(field, value)} <span className="text-xs text-[var(--ink-faint)]">(its own editor opens here in the real version)</span>
    </p>
  );
}

export function DraftState({ draft }: { draft: unknown }) {
  return (
    <details className="mt-8 mb-16 text-xs text-[var(--ink-muted)]">
      <summary className="cursor-pointer">Prototype: the draft config (nothing is saved)</summary>
      <pre className="mt-2 overflow-auto rounded-md bg-[var(--surface-2)] p-3">{JSON.stringify(draft, null, 2)}</pre>
    </details>
  );
}

export { get, show };
