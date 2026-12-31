/** A suggested Word draft reviewed by what it reads (#184): each layout with
 * its counts and a few real requirements, and the IDs that look missed. No
 * pattern is shown; "Edit rules" has those.
 *
 * The counts and rows are the preview's, which the editor runs again after a
 * change. Requirement text comes from the user's documents and is shown as
 * plain text. */
import { useEffect, useRef, useState, type ReactNode } from "react";

import type { ConfigData, Finding, Suggestion } from "@/api/configs";
import type { Schemas } from "@/api/http";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { plainValues, type JsonSchema } from "@/lib/config-settings";
import type { PreviewResult } from "@/lib/preview-graph";
import {
  expectedIds,
  FIRST_COLUMN,
  inOrderOf,
  isLayout,
  layoutsOf,
  offLayouts,
  onLayouts,
  readFirst,
  turnOff,
  turnOn,
  layoutIdOf,
  type Example,
  type LayoutSummary,
  type Missed,
  type OnLayout,
} from "@/lib/review";
import { addSuggestion, groupFindings, hasSuggestion, removeSuggestion } from "@/lib/suggest";
import { cn, plural } from "@/lib/utils";

/** How many are shown before "Show more". */
const EXAMPLES = 3;
const UNSURE = 8;
const MISSED = 20;
const TABLES = 5;

export function DraftReview({
  schema,
  drafted,
  draft,
  onChange,
  suggestions,
  unmapped,
  sample,
  preview,
  current,
  error,
  onRetry,
}: {
  schema: JsonSchema;
  /** The draft as suggested. */
  drafted: ConfigData;
  draft: ConfigData;
  onChange: (data: ConfigData) => void;
  suggestions: Suggestion[];
  unmapped: Finding[];
  /** Set when only part of the folder was read to draft the rules. */
  sample: { scanned: number; found: number } | null;
  preview: PreviewResult | null;
  /** Whether `preview` is of `draft`; otherwise its counts are being updated. */
  current: boolean;
  error: string | null;
  onRetry: () => void;
}) {
  const [side, setSide] = useState<"found" | "missed">("found");
  const folder = preview?.folder ?? null;
  const summaries = folder?.layouts;
  const on = onLayouts(draft, suggestions, summaries, drafted);
  const off = offLayouts(draft, suggestions);
  const turnedOff = off.filter((s) => s.applied);
  const unsure = off.filter((s) => !s.applied);
  const firstColumn = layoutsOf(draft).length === 0 ? summaries?.find((s) => s.id === FIRST_COLUMN) : undefined;
  // What each layout counts is what a run writes, so the total is their sum.
  const total = (summaries ?? []).reduce((sum, s) => sum + s.requirement_count, 0);
  const missed = folder?.missed;
  const otherForm = folder?.other_form;
  const missedCount = (missed?.total ?? 0) + (otherForm?.total ?? 0);
  const plain = plainValues(schema);
  const others = suggestions.filter((s) => !s.applied && !isLayout(s));
  const tables = unreadTables(folder?.documents_to_check ?? []);
  const unsureAt = useRef<HTMLDivElement>(null);
  const [goToUnsure, setGoToUnsure] = useState(false);
  useEffect(() => {
    if (!goToUnsure) return;
    unsureAt.current?.scrollIntoView({ block: "start", behavior: "smooth" });
    unsureAt.current?.focus({ preventScroll: true });
    setGoToUnsure(false);
  }, [goToUnsure]);
  // Turning a layout off or on moves it, so the focus goes with it.
  const toggled = useRef<string | null>(null);
  useEffect(() => {
    if (toggled.current === null) return;
    document.getElementById(toggled.current)?.focus({ preventScroll: true });
    toggled.current = null;
  }, [draft]);
  const toggle = (id: string, data: ConfigData) => {
    toggled.current = `layout-${id}`;
    onChange(data);
  };
  const looks = missedCount === 1 ? "looks" : "look";
  // The layout tried first, and the order there was before.
  const [tried, setTried] = useState<{ id: string; order: string[] } | null>(null);
  const failed = !current && error !== null;
  const offCard = (s: Suggestion) => (
    <LayoutOffCard key={s.id} suggestion={s} title={plain(s.label)} onOn={() => toggle(layoutIdOf(s), turnOn(draft, s, drafted))} />
  );

  return (
    <div className="flex min-h-0 flex-1 flex-col text-[13px]" aria-busy={!current}>
      <div className="border-b border-[var(--border)] px-4 py-3">
        <p role="status" className="m-0 text-base font-semibold text-[var(--ink)]">
          {folder
            ? `${plural(total, "requirement")} from ${plural(folder.documents.length, "document")} · ${missedCount} ${looks} missed${tables.length > 0 ? `, ${plural(tables.length, "table")} to look at` : ""}`
            : "Reading your folder…"}
          {folder && !current && !error && (
            <span className="ml-2 text-xs font-normal text-[var(--ink-muted)]">Updating counts…</span>
          )}
        </p>
        {unsure.length > 0 && (
          <button
            type="button"
            className="mt-0.5 cursor-pointer text-xs font-medium text-[var(--accent-ink)] underline"
            onClick={() => {
              setSide("found");
              setGoToUnsure(true);
            }}
          >
            {plural(unsure.length, "layout")} to decide on
          </button>
        )}
        {sample && folder && (
          <p className="m-0 mt-0.5 text-xs text-[var(--ink-muted)]">
            {sample.scanned} of {sample.found} files were read to draft these rules; the counts are from all{" "}
            {folder.documents.length}.
          </p>
        )}
        {error && (
          <p role="alert" className="m-0 mt-1 text-xs text-[var(--fail)]">
            Couldn&apos;t preview your folder: {error}{" "}
            <button type="button" className="cursor-pointer underline" onClick={onRetry}>
              Retry
            </button>
          </p>
        )}
      </div>

      <div role="group" aria-label="Show" className="flex gap-2 px-4 pt-3 md:hidden">
        {(["found", "missed"] as const).map((value) => (
          <Button
            key={value}
            size="sm"
            variant={side === value ? "default" : "outline"}
            aria-pressed={side === value}
            className="flex-1"
            onClick={() => setSide(value)}
          >
            {value === "found"
              ? `Found ${total}`
              : `Missed ${missedCount}${tables.length > 0 ? ` · ${plural(tables.length, "table")}` : ""}`}
          </Button>
        ))}
      </div>

      <div className="grid min-h-0 flex-1 md:grid-cols-2 md:overflow-hidden">
        <section
          aria-label="Layouts"
          className={cn(
            "flex min-w-0 flex-col gap-3 px-4 py-3 md:overflow-y-auto",
            side !== "found" && "max-md:hidden",
          )}
        >
          <Heading>Layouts</Heading>
          {layoutsOf(draft).length === 0 && (
            <div className="rounded-md bg-[var(--warn-soft)] p-2.5 text-xs text-[var(--warn)]">
              No layout is on. With none, the first column of every table is read
              {firstColumn ? `: ${plural(firstColumn.requirement_count, "requirement")}` : ""}.
            </div>
          )}
          {firstColumn && <Examples summary={firstColumn} title="the first column" />}
          {on.map((layout, at) => (
            <LayoutOnCard
              key={layout.id}
              layout={layout}
              first={at === 0}
              current={current}
              title={plain(layout.title)}
              onOff={() => layout.suggestion && toggle(layout.id, turnOff(draft, layout.suggestion))}
              failed={failed}
              onTryFirst={() => {
                setTried({ id: layout.id, order: on.map((l) => l.id) });
                onChange(readFirst(draft, layout.id));
              }}
              onUndoTryFirst={
                tried?.id === layout.id
                  ? () => {
                      onChange(inOrderOf(draft, tried.order));
                      setTried(null);
                    }
                  : undefined
              }
            />
          ))}

          {turnedOff.length > 0 && (
            <>
              <Heading>Turned off</Heading>
              {turnedOff.map(offCard)}
            </>
          )}

          {unsure.length > 0 && (
            <>
              <div ref={unsureAt} tabIndex={-1}>
                <Heading hint="Turn one on if its rows are requirements.">Not sure</Heading>
              </div>
              {unsure.slice(0, UNSURE).map(offCard)}
              {unsure.length > UNSURE && (
                <Fold title={`${unsure.length - UNSURE} more`}>
                  <div className="space-y-3">
                    {unsure.slice(UNSURE).map(offCard)}
                  </div>
                </Fold>
              )}
            </>
          )}

          {others.length > 0 && (
            <Fold title={`Also suggested (${others.length})`}>
              <ul className="m-0 list-none space-y-2 p-0">
                {others.map((s) => (
                  <li key={s.id} className="flex items-start gap-2.5">
                    <Checkbox
                      id={`review-${s.id}`}
                      className="mt-0.5"
                      checked={hasSuggestion(draft, s)}
                      onCheckedChange={(value) =>
                        onChange(value === true ? addSuggestion(draft, s) : removeSuggestion(draft, s))
                      }
                    />
                    <label htmlFor={`review-${s.id}`} className="cursor-pointer">
                      {plain(s.label)}
                    </label>
                  </li>
                ))}
              </ul>
            </Fold>
          )}
        </section>

        <section
          aria-label="Looks missed"
          className={cn(
            "flex min-w-0 flex-col gap-3 border-[var(--border)] px-4 py-3 md:overflow-y-auto md:border-l",
            side !== "missed" && "max-md:hidden",
          )}
        >
          <Heading hint="IDs like the ones your rules read, but not read.">Looks missed ({missedCount})</Heading>
          {layoutsOf(draft).length === 0 ? (
            <Empty>Turn a layout on to see what it misses.</Empty>
          ) : missed && missed.total > 0 ? (
            <MissedList list={missed} />
          ) : (
            folder &&
            current &&
            missedCount === 0 && (
              <p className="m-0 rounded-md bg-[var(--ok-soft)] p-2.5 text-xs text-[var(--ink)]">
                Nothing looks missed: every ID like the ones your rules read was read.
                {tables.length > 0 && " Check the tables below for requirements written another way."}
              </p>
            )
          )}

          {otherForm && otherForm.total > 0 && (
            <>
              <Heading
                hint={
                  expectedIds(draft).length
                    ? `The rules expect IDs like ${expectedIds(draft).join("; ")}.`
                    : "These are written differently from the IDs the rules expect."
                }
              >
                Different ID form ({otherForm.total})
              </Heading>
              <MissedList list={otherForm} />
            </>
          )}

          {tables.length > 0 && <UnreadTables tables={tables} />}
          {folder && <Warnings documents={folder.documents_to_check ?? []} />}

          {unmapped.length > 0 && (
            <Fold title={`Other findings (${unmapped.length})`}>
              {groupFindings(unmapped).map((group) => (
                <div key={group.title} className="mt-2">
                  <p className="m-0 font-semibold">{group.title}</p>
                  <ul className="m-0 list-disc pl-4 text-[var(--ink-muted)]">
                    {group.findings.map((f) => (
                      <li key={`${f.subject}|${f.evidence}`}>{plain(f.evidence).replaceAll("`", "")}</li>
                    ))}
                  </ul>
                </div>
              ))}
            </Fold>
          )}
        </section>
      </div>
    </div>
  );
}

function Heading({ children, hint }: { children: ReactNode; hint?: string }) {
  return (
    <div>
      <h3 className="m-0 text-[11px] font-semibold tracking-wide text-[var(--ink-faint)] uppercase">{children}</h3>
      {hint && <p className="m-0 mt-0.5 text-xs text-[var(--ink-muted)]">{hint}</p>}
    </div>
  );
}

function Empty({ children }: { children: ReactNode }) {
  return <p className="m-0 text-xs text-[var(--ink-muted)]">{children}</p>;
}

function Fold({ title, children }: { title: string; children: ReactNode }) {
  return (
    <details className="text-xs">
      <summary className="cursor-pointer font-semibold text-[var(--ink-muted)]">{title}</summary>
      <div className="mt-2">{children}</div>
    </details>
  );
}

function Card({ children, faded = false }: { children: ReactNode; faded?: boolean }) {
  return (
    <div
      className={cn(
        "rounded-lg border border-[var(--border)] bg-[var(--surface)] p-3",
        faded && "border-dashed bg-transparent",
      )}
    >
      {children}
    </div>
  );
}

function LayoutOnCard({
  layout,
  title,
  first,
  current,
  failed,
  onOff,
  onTryFirst,
  onUndoTryFirst,
}: {
  layout: OnLayout;
  title: string;
  first: boolean;
  current: boolean;
  /** The preview of the latest change failed. */
  failed: boolean;
  onOff: () => void;
  onTryFirst: () => void;
  /** Set for the layout that was tried first. */
  onUndoTryFirst?: () => void;
}) {
  const id = `layout-${layout.id}`;
  const { summary } = layout;
  return (
    <Card>
      <div className="flex items-start gap-2.5">
        {layout.suggestion && (
          <Checkbox
            id={id}
            className="mt-0.5"
            checked
            disabled={layout.locked}
            aria-describedby={layout.locked ? `${id}-why` : undefined}
            onCheckedChange={onOff}
          />
        )}
        <div className="min-w-0 flex-1">
          <label htmlFor={id} className="block font-medium break-words text-[var(--ink)]">
            {title}
          </label>
          <p className={cn("m-0 mt-0.5 text-xs text-[var(--ink-muted)]", !current && "opacity-60")}>
            {summary
              ? `${plural(summary.requirement_count, "requirement")} in ${plural(summary.document_count, "document")}`
              : failed
                ? "Not counted"
                : current
                  ? "Reads nothing"
                  : "Counting…"}
          </p>
          {layout.locked && (
            <p id={`${id}-why`} className="m-0 mt-0.5 text-xs text-[var(--ink-faint)]">
              Stays on: with no layout, the first column of every table would be read instead.
            </p>
          )}
          {onUndoTryFirst && (
            <p className="m-0 mt-1 text-xs text-[var(--ink-muted)]">
              Tried first.{" "}
              <button type="button" className="cursor-pointer underline" onClick={onUndoTryFirst}>
                Undo
              </button>
            </p>
          )}
          {!summary && current && !first && (
            <p className="m-0 mt-1 text-xs text-[var(--warn)]">
              The layouts above take what it would read.{" "}
              <button type="button" className="cursor-pointer underline" onClick={onTryFirst}>
                Try it first
              </button>
            </p>
          )}
        </div>
      </div>
      {summary && <Examples summary={summary} title={title} />}
    </Card>
  );
}

function LayoutOffCard({ suggestion, title, onOn }: { suggestion: Suggestion; title: string; onOn: () => void }) {
  const id = `layout-${layoutIdOf(suggestion)}`;
  const count = suggestion.sample_count ?? 0;
  const prefixes = suggestion.prefixes ?? [];
  return (
    <Card faded>
      <div className="flex items-start gap-2.5">
        <Checkbox id={id} className="mt-0.5" checked={false} onCheckedChange={onOn} />
        <div className="min-w-0 flex-1">
          <label htmlFor={id} className="block cursor-pointer font-medium break-words text-[var(--ink)]">
            {title}
          </label>
          <p className="m-0 mt-0.5 text-xs text-[var(--ink-muted)]">
            About {count} in the sample{prefixes.length > 0 && ` · ${prefixes.join(", ")}`}
          </p>
          {suggestion.doubt && (
            <p className="m-0 mt-0.5 text-xs text-[var(--ink-faint)]">Unsure: {suggestion.doubt.replaceAll("`", "")}</p>
          )}
        </div>
      </div>
      <Rows rows={suggestion.samples ?? []} />
    </Card>
  );
}

function Examples({ summary, title }: { summary: LayoutSummary; title: string }) {
  const [shown, setShown] = useState(EXAMPLES);
  const left = summary.examples.length - shown;
  return (
    <>
      <Rows rows={summary.examples.slice(0, shown)} />
      {left > 0 && (
        <button
          type="button"
          className="mt-1.5 cursor-pointer text-xs font-medium text-[var(--accent-ink)] underline"
          aria-label={`Show ${left} more from ${title}`}
          onClick={() => setShown(summary.examples.length)}
        >
          Show {left} more
        </button>
      )}
      {summary.long_count > 0 && (
        <div className="mt-2">
          <Fold
            title={`${plural(summary.long_count, "very long requirement")}. ${summary.long_count === 1 ? "It" : "They"} may include text that isn't part of ${summary.long_count === 1 ? "it" : "them"}.`}
          >
            <Rows rows={summary.long} />
          </Fold>
        </div>
      )}
    </>
  );
}

function Rows({ rows }: { rows: (Schemas["SampleOut"] | Example)[] }) {
  if (rows.length === 0) return null;
  return (
    <ul className="m-0 mt-2 list-none space-y-1.5 p-0">
      {rows.map((row) => (
        <li key={`${row.document}|${row.id}`} className="border-t border-[var(--border)] pt-1.5">
          <p className="m-0 line-clamp-3 break-words whitespace-pre-line text-[var(--ink)]">
            <span className="mr-1.5 font-semibold">{row.id}</span>
            {row.text || <span className="text-[var(--warn)]">No text</span>}
          </p>
          <p className="m-0 text-[11px] break-all text-[var(--ink-faint)]">
            {row.document}
            {"long" in row && row.long && <span className="text-[var(--warn)]"> · {row.words} words</span>}
          </p>
        </li>
      ))}
    </ul>
  );
}

function place({ table, heading, column }: Missed): string {
  const under = heading ? ` under “${heading}”` : "";
  return table === null ? `A line${under}` : `Table ${table}${under}, ${column}`;
}

function MissedList({ list }: { list: Schemas["MissedListOut"] }) {
  const [all, setAll] = useState(false);
  const items = list.items ?? [];
  const shown = all ? items : items.slice(0, MISSED);
  return (
    <>
      <ul className="m-0 list-none space-y-1.5 p-0">
        {shown.map((m) => (
          <li
            key={`${m.document}|${m.id}`}
            className="rounded-md border border-[var(--border)] border-l-2 border-l-[var(--warn)] bg-[var(--surface)] px-2.5 py-1.5"
          >
            <p className="m-0 line-clamp-2 break-words text-[var(--ink)]">
              <span className="mr-1.5 font-semibold">{m.id}</span>
              {m.text}
            </p>
            <p className="m-0 text-[11px] break-words text-[var(--ink-faint)]">
              {m.document} · {place(m)}
            </p>
          </li>
        ))}
      </ul>
      {items.length > shown.length && (
        <button
          type="button"
          className="cursor-pointer text-xs font-medium text-[var(--accent-ink)] underline"
          onClick={() => setAll(true)}
        >
          Show {items.length - shown.length} more
        </button>
      )}
      {(list.total ?? 0) > items.length && <Empty>Only the first {items.length} are listed.</Empty>}
    </>
  );
}

type UnreadTable = Schemas["UnreadTableOut"] & { document: string };

/** The folder's tables nothing read, the ones with the most IDs first. */
function unreadTables(documents: Schemas["DocumentToCheckOut"][]): UnreadTable[] {
  return documents
    .flatMap((d) => d.unread_tables.map((t) => ({ document: d.document, ...t })))
    .sort((a, b) => b.id_count - a.id_count || a.document.localeCompare(b.document) || a.position - b.position);
}

/** A whole table of requirements under a prefix the draft doesn't know is
 * only found here, so the biggest ones are open. */
function UnreadTables({ tables }: { tables: UnreadTable[] }) {
  const list = (some: UnreadTable[]) => (
    <ul className="m-0 flex list-none flex-col gap-1.5 p-0">
      {some.map((t) => (
        <li
          key={`${t.document}|${t.position}`}
          className="rounded-md border border-[var(--border)] bg-[var(--surface)] px-2.5 py-1.5"
        >
          <p className="m-0 break-words text-[var(--ink)]">
            {t.ids.join(", ")}
            {t.id_count > t.ids.length && ` and ${t.id_count - t.ids.length} more`}
          </p>
          <p className="m-0 text-[11px] break-words text-[var(--ink-faint)]">
            {t.document} · Table {t.position}
            {t.heading && ` under “${t.heading}”`}, {t.column} · {plural(t.id_count, "ID")}
          </p>
        </li>
      ))}
    </ul>
  );
  return (
    <>
      <Heading hint="Nothing was read from these. Some may only refer to other things.">
        Tables no rule reads: are these requirements? ({tables.length})
      </Heading>
      {list(tables.slice(0, TABLES))}
      {tables.length > TABLES && <Fold title={`${tables.length - TABLES} more`}>{list(tables.slice(TABLES))}</Fold>}
    </>
  );
}

function Warnings({ documents }: { documents: Schemas["DocumentToCheckOut"][] }) {
  const warned = documents.filter((d) => d.warnings.length > 0);
  if (warned.length === 0) return null;
  return (
    <Fold title={`Warnings (${plural(warned.length, "document")})`}>
      <ul className="m-0 list-disc pl-4">
        {warned.map((d) => (
          <li key={d.document}>
            {d.document}: {d.warnings.join(" ")}
          </li>
        ))}
      </ul>
    </Fold>
  );
}
