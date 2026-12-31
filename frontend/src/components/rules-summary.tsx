/** The readable summary (#155, ADR-0042): the config as sentences saying
 * what Knotlore will do, then the other settings and the rules. Every value
 * is a chip that opens its editor. The words are the schema's. */
import { LayoutsSection } from "@/components/layouts-section";
import { Plus } from "lucide-react";

import {
  restSettings,
  shownValue,
  summarySentences,
  valueLines,
  type ConfigData,
  type JsonSchema,
  type RuleList,
  type Setting,
} from "@/lib/config-settings";
import { RULE_LISTS } from "@/lib/rule-ids";
import { cn } from "@/lib/utils";

type Chips = {
  openKey: string | null;
  errorKeys: Set<string>;
  onOpen: (key: string) => void;
};

export function RulesSummary({
  schema,
  data,
  onStartOver,
  onAddRule,
  onChange,
  ...chips
}: Chips & {
  schema: JsonSchema;
  data: ConfigData;
  onChange: (data: ConfigData) => void;
  /** Goes through the questions again; absent when there are none. */
  onStartOver?: () => void;
  onAddRule: (list: RuleList) => void;
}) {
  const rest = restSettings(schema, data);
  const sentences = summarySentences(schema, data);
  const listsLayouts = (parts: (typeof sentences)[number]) =>
    parts.length === 1 && typeof parts[0] === "object" && parts[0].key === "layouts";
  return (
    <section aria-label="Summary" className="px-5 py-4">
      <div className="mb-3 flex items-baseline justify-between gap-3">
        <h2 className="text-lg font-semibold">What Knotlore will do</h2>
        {onStartOver && (
          <button type="button" className="cursor-pointer text-xs text-[var(--accent)] underline" onClick={onStartOver}>
            Start over
          </button>
        )}
      </div>

      <div className="space-y-2 text-sm leading-7">
        {sentences.map((parts, i) => {
          const [only] = parts;
          // The layouts are edited in place (#184).
          if (listsLayouts(parts) && typeof only === "object") {
            const lines = valueLines(only, data).map((line) => line.text);
            return <LayoutsSection key={i} schema={schema} data={data} onChange={onChange} lines={lines} />;
          }
          // Another sentence that is only a list shows a line for each entry.
          if (parts.length === 1 && typeof only === "object" && only.schema.type === "array") {
            return (
              <ul key={i} aria-label={only.title} className="list-disc pl-5">
                {valueLines(only, data).map((line, j) => (
                  <li key={j}>{line.text}</li>
                ))}
              </ul>
            );
          }
          return (
            <p key={i}>
              {parts.map((part, j) =>
                typeof part === "string" ? (
                  <span key={j}>{part}</span>
                ) : (
                  <Chip
                    key={j}
                    settingKey={part.key}
                    title={part.title}
                    openKey={chips.openKey}
                    onOpen={chips.onOpen}
                    hasError={chips.errorKeys.has(part.key)}
                  >
                    {shownValue(part, data).text ?? part.defaultText ?? "not set"}
                  </Chip>
                ),
              )}
            </p>
          );
        })}
        {/* With no layouts there is no sentence for them, and one can be added. */}
        {schema.properties?.layouts && !sentences.some(listsLayouts) && (
          <LayoutsSection schema={schema} data={data} onChange={onChange} lines={[]} />
        )}
      </div>

      {rest.length > 0 && (
        <>
          <h3 className="mt-6 mb-2 text-sm font-semibold text-[var(--ink-muted)]">It will also…</h3>
          <ul className="space-y-2.5 text-sm">
            {rest.map((setting) => (
              <RestSetting key={setting.key} setting={setting} data={data} onAddRule={onAddRule} {...chips} />
            ))}
          </ul>
        </>
      )}
    </section>
  );
}

function RestSetting({
  setting,
  data,
  onAddRule,
  ...chips
}: Chips & { setting: Setting; data: ConfigData; onAddRule: (list: RuleList) => void }) {
  const list = RULE_LISTS.find((l) => l.list === setting.key)?.list;
  const lines = valueLines(setting, data);
  const value = shownValue(setting, data);

  return (
    <li>
      <span className="mr-1.5 text-[var(--ink-muted)]">{setting.title}:</span>
      {lines.length === 0 && (
        <>
          <Chip settingKey={setting.key} title={setting.title} openKey={chips.openKey} onOpen={chips.onOpen} hasError={chips.errorKeys.has(setting.key)}>
            {value.text ?? "Using the default"}
          </Chip>
          {value.text === null && setting.defaultText && (
            <span className="ml-1.5 text-xs text-[var(--ink-faint)]">{setting.defaultText}</span>
          )}
        </>
      )}
      {lines.length > 0 && (
        <ul className="mt-1 space-y-1">
          {lines.map((line, i) => (
            <li key={`${line.key}-${i}`}>
              <Chip
                settingKey={line.key}
                title={setting.title}
                raw={line.pattern}
                openKey={chips.openKey}
                onOpen={chips.onOpen}
                hasError={chips.errorKeys.has(line.key)}
              >
                {line.text}
              </Chip>
            </li>
          ))}
        </ul>
      )}
      {list && (
        <button
          type="button"
          className="mt-1 ml-1.5 inline-flex cursor-pointer items-center gap-1 text-xs text-[var(--accent)]"
          aria-label={`Add to ${setting.title}`}
          onClick={() => onAddRule(list)}
        >
          <Plus size={12} /> Add
        </button>
      )}
    </li>
  );
}

function Chip({
  settingKey,
  title,
  raw,
  hasError,
  openKey,
  onOpen,
  children,
}: Pick<Chips, "openKey" | "onOpen"> & {
  settingKey: string;
  title: string;
  /** A rule's pattern as written, on hover. */
  raw?: string;
  hasError: boolean;
  children: React.ReactNode;
}) {
  return (
    <button
      type="button"
      data-setting={settingKey}
      title={raw ? `Pattern: ${raw}` : `Change: ${title}`}
      aria-pressed={openKey === settingKey}
      onClick={() => onOpen(settingKey)}
      className={cn(
        "cursor-pointer rounded-md border px-1.5 text-left font-medium break-words",
        hasError
          ? "border-[var(--fail)] bg-[var(--fail-soft)]"
          : openKey === settingKey
            ? "border-[var(--accent)] bg-[var(--accent-soft)] text-[var(--accent-ink)]"
            : "border-[var(--border)] bg-[var(--surface-2)] hover:border-[var(--accent)]",
      )}
    >
      {children}
      {hasError && <span className="sr-only"> (has errors)</span>}
    </button>
  );
}
