/** One setting's or rule's editor (#155): its help and example from the
 * config's schema, a plain reading of a pattern, and the schema-generated
 * form for just that part of the config. */
import { RuleForm } from "@/components/rule-form";
import type { CredentialVariable } from "@/lib/credentials";
import type { ConfigData, FormEntry, Setting } from "@/lib/config-settings";
import { readPattern } from "@/lib/pattern-reading";

export type EditorData = {
  data: ConfigData;
  onChange: (data: ConfigData) => void;
  credentials?: CredentialVariable[];
  savedData?: ConfigData;
};

export function SettingEditor({
  entry,
  setting,
  ...form
}: EditorData & {
  entry: FormEntry;
  /** Absent for a rule, whose fields carry their own help. */
  setting?: Setting;
}) {
  const value = entry.read(form.data);
  const isPattern = setting ? setting.schema["x-kind"] === "pattern" : entry.rule !== null;
  const pattern = isPattern ? value[setting ? setting.path[setting.path.length - 1]! : "pattern"] : undefined;
  const reading = typeof pattern === "string" ? readPattern(pattern) : null;

  return (
    <div>
      {setting?.help && <p className="mb-3 text-xs text-[var(--ink-muted)]">{setting.help}</p>}
      <RuleForm key={entry.key} entry={entry} {...form} />
      {reading !== null && (
        <p className="mb-2 text-xs text-[var(--ink-muted)]">
          Reads as <strong className="text-[var(--ink)]">{reading}</strong>
        </p>
      )}
      {setting?.example && <p className="text-xs text-[var(--ink-faint)]">For example: {setting.example}</p>}
      {setting?.defaultText && entry.read(form.data)[setting.path[setting.path.length - 1]!] === undefined && (
        <p className="mt-1 text-xs text-[var(--ink-faint)]">Using the default: {setting.defaultText}</p>
      )}
    </div>
  );
}
