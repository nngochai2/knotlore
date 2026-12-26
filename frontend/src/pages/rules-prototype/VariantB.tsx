/** PROTOTYPE (throwaway) · Variant B, "Guided questions": one question per
 * screen, in plain words, for the essential settings only; then a summary.
 * Advanced settings are offered only at the end, as "Fine-tune". */
import { useState } from "react";

import { SOURCE_NAMES, isSet, ruleLines, show } from "./catalogue";
import { DraftState, SimpleEditor, get, useDraft, type VariantProps } from "./shared";

export const nameB = "Guided questions";

export function VariantB({ config }: VariantProps) {
  const { draft, fields, update } = useDraft(config);
  const questions = fields.filter((f) => f.essential);
  const [step, setStep] = useState(0);
  const [fineTune, setFineTune] = useState(false);
  const done = step >= questions.length;
  const f = questions[step];

  return (
    <div className="mx-auto flex max-w-xl flex-col py-10">
      <p className="text-xs text-[var(--ink-faint)]">
        Setting up {SOURCE_NAMES[config.source_type]} · {config.title}
      </p>
      <div className="my-3 flex gap-1">
        {questions.map((q, i) => (
          <button
            key={q.path.join(".")}
            type="button"
            onClick={() => setStep(i)}
            className={`h-1.5 flex-1 rounded-full ${i <= step ? "bg-[var(--accent)]" : "bg-[var(--surface-2)]"}`}
            aria-label={q.label}
          />
        ))}
      </div>

      {!done && f && (
        <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-8">
          <p className="mb-1 text-xs text-[var(--ink-faint)]">
            Question {step + 1} of {questions.length}
          </p>
          <h2 className="mb-2 text-xl font-semibold">{f.question ?? f.label}</h2>
          <p className="mb-5 text-sm text-[var(--ink-muted)]">{f.help}</p>
          {f.kind === "map" || f.kind === "rules" ? (
            <ul className="mb-2 space-y-1 text-sm">
              {ruleLines(f, get(draft, f.path)).map((line) => (
                <li key={line} className="rounded bg-[var(--surface-2)] px-3 py-1.5">{line}</li>
              ))}
              {!isSet(get(draft, f.path)) && <li className="text-[var(--ink-faint)]">{f.defaultText}</li>}
            </ul>
          ) : (
            <SimpleEditor field={f} value={get(draft, f.path)} onChange={(v) => update(f, v)} />
          )}
          {f.example && <p className="mt-2 text-xs text-[var(--ink-faint)]">For example: {f.example}</p>}
          <div className="mt-8 flex justify-between">
            <button type="button" disabled={step === 0} onClick={() => setStep((s) => s - 1)} className="text-sm text-[var(--ink-muted)] disabled:opacity-40">
              ← Back
            </button>
            <button type="button" onClick={() => setStep((s) => s + 1)} className="rounded-md bg-[var(--primary)] px-4 py-2 text-sm font-medium text-[var(--on-solid)]">
              {step === questions.length - 1 ? "See summary" : "Next →"}
            </button>
          </div>
        </div>
      )}

      {done && (
        <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-8">
          <h2 className="mb-4 text-xl font-semibold">Here's what Knotlore will do</h2>
          <dl className="space-y-3 text-sm">
            {questions.map((q, i) => (
              <div key={q.path.join(".")} className="flex items-start justify-between gap-4">
                <div>
                  <dt className="text-[var(--ink-muted)]">{q.label}</dt>
                  <dd className="font-medium">{show(q, get(draft, q.path))}</dd>
                </div>
                <button type="button" onClick={() => setStep(i)} className="text-xs text-[var(--accent)] underline">
                  Change
                </button>
              </div>
            ))}
          </dl>
          <div className="mt-6 flex items-center justify-between border-t border-[var(--border)] pt-4">
            <button type="button" onClick={() => setFineTune((x) => !x)} className="text-sm text-[var(--accent)] underline">
              {fineTune ? "Hide fine-tuning" : "Fine-tune (optional)"}
            </button>
            <button type="button" className="rounded-md bg-[var(--primary)] px-4 py-2 text-sm font-medium text-[var(--on-solid)]">
              Save (prototype: does nothing)
            </button>
          </div>
          {fineTune && (
            <div className="mt-4 space-y-4">
              {fields
                .filter((x) => !x.essential)
                .map((x) => (
                  <div key={x.path.join(".")}>
                    <p className="text-sm font-medium">{x.label}</p>
                    <p className="mb-1 text-xs text-[var(--ink-muted)]">{x.help}</p>
                    <SimpleEditor field={x} value={get(draft, x.path)} onChange={(v) => update(x, v)} />
                  </div>
                ))}
            </div>
          )}
        </div>
      )}
      <DraftState draft={draft} />
    </div>
  );
}
