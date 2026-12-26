/** PROTOTYPE (throwaway) · Variant A, "Essentials first": one form, the few
 * settings that matter at the top in plain words with examples; everything
 * else folded into Advanced, showing "Using the default" until changed. */
import { useState } from "react";

import { SOURCE_NAMES, isSet, ruleLines } from "./catalogue";
import { DraftState, SimpleEditor, get, useDraft, type VariantProps } from "./shared";

export const nameA = "Essentials first";

export function VariantA({ config }: VariantProps) {
  const { draft, fields, update } = useDraft(config);
  const [open, setOpen] = useState(false);
  const essentials = fields.filter((f) => f.essential);
  const advanced = fields.filter((f) => !f.essential);
  const changed = advanced.filter((f) => isSet(get(draft, f.path))).length;

  return (
    <div className="mx-auto max-w-2xl py-6">
      <p className="text-xs font-semibold tracking-wide text-[var(--ink-faint)] uppercase">{SOURCE_NAMES[config.source_type]}</p>
      <h1 className="mb-1 text-xl font-semibold">{config.title}</h1>
      <p className="mb-6 text-sm text-[var(--ink-muted)]">These are the settings most sources need. The rest have sensible defaults.</p>

      <section className="space-y-5 rounded-lg border border-[var(--border)] bg-[var(--surface)] p-5">
        {essentials.map((f) => (
          <div key={f.path.join(".")}>
            <label className="text-sm font-semibold">{f.label}</label>
            <p className="mb-1.5 text-xs text-[var(--ink-muted)]">
              {f.help}
              {f.example && <span className="text-[var(--ink-faint)]"> Example: {f.example}</span>}
            </p>
            {f.kind === "rules" || f.kind === "map" ? (
              <ul className="space-y-1 text-sm">
                {ruleLines(f, get(draft, f.path)).map((line) => (
                  <li key={line} className="rounded bg-[var(--surface-2)] px-2 py-1">{line}</li>
                ))}
                {ruleLines(f, get(draft, f.path)).length === 0 && <li className="text-[var(--ink-faint)]">{f.defaultText}</li>}
              </ul>
            ) : (
              <SimpleEditor field={f} value={get(draft, f.path)} onChange={(v) => update(f, v)} />
            )}
          </div>
        ))}
      </section>

      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        className="mt-4 flex w-full items-center justify-between rounded-lg border border-[var(--border)] bg-[var(--surface)] px-5 py-3 text-left text-sm"
      >
        <span className="font-semibold">Advanced {open ? "▾" : "▸"}</span>
        <span className="text-[var(--ink-muted)]">
          {advanced.length} settings · {changed === 0 ? "all using defaults" : `${changed} changed`}
        </span>
      </button>
      {open && (
        <section className="mt-2 divide-y divide-[var(--border)] rounded-lg border border-[var(--border)] bg-[var(--surface)]">
          {advanced.map((f) => {
            const v = get(draft, f.path);
            return (
              <div key={f.path.join(".")} className="grid grid-cols-[1fr_1.3fr] gap-4 px-5 py-3">
                <div>
                  <p className="text-sm font-medium">{f.label}</p>
                  <p className="text-xs text-[var(--ink-muted)]">{f.help}</p>
                  {!isSet(v) && <p className="mt-1 text-xs text-[var(--ok)]">Using the default: {f.defaultText ?? "none"}</p>}
                </div>
                {f.kind === "rules" ? (
                  <ul className="space-y-1 text-xs">
                    {ruleLines(f, v).map((line) => (
                      <li key={line} className="rounded bg-[var(--surface-2)] px-2 py-1">{line}</li>
                    ))}
                  </ul>
                ) : (
                  <SimpleEditor field={f} value={v} onChange={(x) => update(f, x)} />
                )}
              </div>
            );
          })}
        </section>
      )}
      <DraftState draft={draft} />
    </div>
  );
}
