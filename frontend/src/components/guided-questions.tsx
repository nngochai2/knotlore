/** Guided questions (#155, ADR-0042): one essential setting per screen, in
 * the schema's words, with a progress bar to move between them. */
import { SettingEditor, type EditorData } from "@/components/setting-editor";
import { Button } from "@/components/ui/button";
import { settingEntry, type Setting, type Step } from "@/lib/config-settings";
import { cn } from "@/lib/utils";

export function GuidedQuestions({
  questions,
  step,
  onStep,
  errorKeys,
  ...form
}: EditorData & {
  questions: Setting[];
  step: number;
  onStep: (step: Step) => void;
  errorKeys: Set<string>;
}) {
  const question = questions[step]!;
  const last = step === questions.length - 1;

  return (
    <section aria-label="Guided questions" className="px-5 py-4">
      <ol className="mb-4 flex gap-1">
        {questions.map((q, i) => (
          <li key={q.key} className="flex-1">
            <button
              type="button"
              title={q.title}
              aria-label={`Question ${i + 1}: ${q.title}`}
              aria-current={i === step ? "step" : undefined}
              onClick={() => onStep(i)}
              className="block w-full cursor-pointer py-1.5"
            >
              <span
                className={cn(
                  "block h-1.5 rounded-full",
                  errorKeys.has(q.key) ? "bg-[var(--fail)]" : i <= step ? "bg-[var(--accent)]" : "bg-[var(--surface-2)]",
                )}
              />
            </button>
          </li>
        ))}
      </ol>

      <p className="text-xs text-[var(--ink-faint)]">
        Question {step + 1} of {questions.length}
      </p>
      <h2 className="mt-1 mb-2 text-lg font-semibold">{question.question ?? question.title}</h2>
      <SettingEditor key={question.key} entry={settingEntry(question, form.data)} setting={question} {...form} />

      <div className="mt-6 flex items-center justify-between">
        <Button size="sm" variant="ghost" disabled={step === 0} onClick={() => onStep(step - 1)}>
          Back
        </Button>
        <button
          type="button"
          className="cursor-pointer text-xs text-[var(--ink-muted)] underline"
          onClick={() => onStep("summary")}
        >
          Skip to the summary
        </button>
        <Button size="sm" onClick={() => onStep(last ? "summary" : step + 1)}>
          {last ? "See summary" : "Next"}
        </Button>
      </div>
    </section>
  );
}
