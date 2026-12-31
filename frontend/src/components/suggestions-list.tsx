/** Beside the Rules editor for a suggested draft (#153, ADR-0046): what the
 * draft is based on, the uncertain suggestions the user can tick into it,
 * and what in the folder matches no type or isn't included. */
import type { ConfigData, Finding, Suggestion } from "@/api/configs";
import { plainValues, type JsonSchema } from "@/lib/config-settings";
import { Checkbox } from "@/components/ui/checkbox";
import { isLayout, turnOn } from "@/lib/review";
import { addSuggestion, evidenceParts, groupFindings, hasSuggestion, removeSuggestion } from "@/lib/suggest";

export function SuggestionsList({
  drafted,
  schema,
  suggestions,
  unmapped,
  notice,
  draft,
  onChange,
}: {
  /** The draft as suggested, which says where a layout goes back. */
  drafted: ConfigData;
  /** The draft's schema, which names its types plainly. */
  schema: JsonSchema;
  suggestions: Suggestion[];
  unmapped: Finding[];
  notice: string | null;
  draft: ConfigData;
  onChange: (data: ConfigData) => void;
}) {
  // A layout turned off on the review is no longer in the draft: it is listed
  // to add again.
  const inDraft = (s: Suggestion) => s.applied && (!isLayout(s) || hasSuggestion(draft, s));
  const applied = suggestions.filter(inDraft);
  const uncertain = suggestions.filter((s) => !inDraft(s));
  const groups = groupFindings(unmapped);
  const plain = plainValues(schema);

  return (
    <aside
      aria-label="Suggestions"
      className="w-80 shrink-0 space-y-5 overflow-y-auto border-l border-[var(--border)] px-4 py-3 text-[13px]"
    >
      {notice && (
        <p role="status" className="rounded-md bg-[var(--warn-soft)] p-2.5 text-xs text-[var(--warn)]">
          {notice}
        </p>
      )}

      <Section title="To add" hint="Less certain: tick one to put it in the draft.">
        {uncertain.length === 0 ? (
          <Empty>Nothing uncertain.</Empty>
        ) : (
          uncertain.map((s) => {
            const checked = hasSuggestion(draft, s);
            const id = `suggestion-${s.id}`;
            return (
              <li key={s.id} className="flex items-start gap-2.5">
                <Checkbox
                  id={id}
                  className="mt-0.5"
                  checked={checked}
                  onCheckedChange={(value) => {
                    if (value !== true) onChange(removeSuggestion(draft, s));
                    else onChange(isLayout(s) ? turnOn(draft, s, drafted) : addSuggestion(draft, s));
                  }}
                />
                <label htmlFor={id} className="min-w-0 cursor-pointer">
                  <span className="block text-[var(--ink)]">{plain(s.label)}</span>
                  <Evidence text={plain(s.evidence)} />
                </label>
              </li>
            );
          })
        )}
      </Section>

      <Section title="In the draft" hint="What each rule here is based on.">
        {applied.length === 0 ? (
          <Empty>Nothing was certain enough; the defaults are kept.</Empty>
        ) : (
          applied.map((s) => (
            <li key={s.id}>
              <span className="block text-[var(--ink)]">{plain(s.label)}</span>
              <Evidence text={plain(s.evidence)} />
            </li>
          ))
        )}
      </Section>

      {groups.map((group) => (
        <Section key={group.title} title={group.title}>
          {group.findings.map((f) => (
            <li key={`${f.subject}|${f.evidence}`}>
              <Evidence text={plain(f.evidence)} className="text-[var(--ink-muted)]" />
            </li>
          ))}
        </Section>
      ))}
    </aside>
  );
}

function Section({ title, hint, children }: { title: string; hint?: string; children: React.ReactNode }) {
  return (
    <section>
      <h3 className="text-[11px] font-semibold tracking-wide text-[var(--ink-faint)] uppercase">{title}</h3>
      {hint && <p className="mt-0.5 text-xs text-[var(--ink-faint)]">{hint}</p>}
      <ul className="mt-2 space-y-2">{children}</ul>
    </section>
  );
}

function Empty({ children }: { children: React.ReactNode }) {
  return <li className="text-xs text-[var(--ink-faint)]">{children}</li>;
}

function Evidence({ text, className = "text-[var(--ink-faint)]" }: { text: string; className?: string }) {
  return (
    <span className={`mt-0.5 block text-xs ${className}`}>
      {evidenceParts(text).map((part, i) =>
        part.code ? (
          <code key={i} className="rounded bg-[var(--surface-2)] px-1 text-[11px] text-[var(--ink)]">
            {part.text}
          </code>
        ) : (
          <span key={i}>{part.text}</span>
        ),
      )}
    </span>
  );
}
