/** Word rules reviewed by what they read: a suggested draft (#184), or a
 * source's saved rules (#215). Each layout with its counts and a few real
 * requirements, and the IDs that look missed. No pattern is shown; "Edit
 * rules" has those.
 *
 * The counts and rows are the preview's, which the editor runs again after a
 * change. Requirement text comes from the user's documents and is shown as
 * plain text. */
import { useEffect, useRef, useState, type ReactNode } from "react";

import type { ConfigData, Finding, Suggestion } from "@/api/configs";
import type { Schemas } from "@/api/http";
import { CellPicker } from "@/components/cell-picker";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { plainValues, sameConfig, type JsonSchema } from "@/lib/config-settings";
import { offeredBy, type Target } from "@/lib/correct";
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
  requirementTotal,
  turnOff,
  turnOn,
  layoutIdOf,
  type Example,
  type LayoutSummary,
  type Missed,
  type OnLayout,
} from "@/lib/review";
import { totalWith } from "@/lib/source-review";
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
  sourcePath,
  uploaded = false,
  saved,
}: {
  /** The folder being reviewed, which picks are read from. */
  sourcePath: string;
  uploaded?: boolean;
  schema: JsonSchema;
  /** The draft as suggested, or the rules as saved. */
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
  /** Set for saved rules: what they read, to compare a change with, and the
   * ways on from what the review can't do. */
  saved?: {
    layouts: LayoutSummary[] | undefined;
    errorAction?: ReactNode;
    noLayoutsActions?: ReactNode;
  };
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
  const total = requirementTotal(summaries);
  const edited = !sameConfig(draft, drafted);
  const savedTotal = saved?.layouts ? requirementTotal(saved.layouts) : null;
  const savedCount = (id: string) => saved?.layouts?.find((s) => s.id === id)?.requirement_count ?? 0;
  // A layout removed in "Edit rules" has no card to say what it read.
  const removed = saved
    ? (layoutsOf(drafted) as { id: string; name?: string }[]).filter(
        (l) => !layoutsOf(draft).some((kept) => kept.id === l.id),
      )
    : [];
  // Picking adds a first layout, and from then on only layouts are read:
  // everything else the saved rules read would be lost.
  const canPick = !saved || layoutsOf(draft).length > 0;
  const missed = folder?.missed;
  const otherForm = folder?.other_form;
  const missedCount = (missed?.total ?? 0) + (otherForm?.total ?? 0);
  const plain = plainValues(schema);
  const others = suggestions.filter((s) => !s.applied && !isLayout(s));
  const tables = unreadTables(folder?.documents_to_check ?? []);
  // The table being picked from, and the draft as it was before the last pick.
  const [picking, setPicking] = useState<Target | null>(null);
  const [undo, setUndo] = useState<{ previous: ConfigData; applied: ConfigData } | null>(null);
  const kinds = new Map((layoutsOf(draft) as { id: string; kind?: string }[]).map((l) => [l.id, l.kind]));
  const offered = new Map(tables.map((t) => [t, offeredBy(t, off)]));
  const pick = canPick ? setPicking : undefined;
  const goTo = (s: Suggestion) => {
    setSide("found");
    const box = document.getElementById(`layout-${layoutIdOf(s)}`);
    box?.closest("details")?.setAttribute("open", "");
    box?.scrollIntoView({ block: "center", behavior: "smooth" });
    box?.focus({ preventScroll: true });
  };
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
    <LayoutOffCard
      key={s.id}
      suggestion={s}
      title={plain(s.label)}
      listed={[...offered.values()].filter((found) => found === s).length}
      onOn={() => toggle(layoutIdOf(s), turnOn(draft, s, drafted))}
    />
  );

  return (
    <div className="flex min-h-0 flex-1 flex-col text-[13px]" aria-busy={!current}>
      <div className="border-b border-[var(--border)] px-4 py-3">
        <p role="status" id="review-headline" tabIndex={-1} className="m-0 text-base font-semibold text-[var(--ink)]">
          {folder
            ? `${totalWith(total, savedTotal, edited && current)} from ${plural(folder.documents.length, "document")} · ${missedCount} ${looks} missed${tables.length > 0 ? `, ${plural(tables.length, "table")} to look at` : ""}`
            : error
              ? `Your ${uploaded ? "files" : "folder"} couldn't be read`
              : `Reading your ${uploaded ? "files" : "folder"}…`}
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
        {undo?.applied === draft && (
          <p className="m-0 mt-0.5 text-xs text-[var(--ink-muted)]">
            Change applied.{" "}
            <button
              type="button"
              className="cursor-pointer underline"
              onClick={() => {
                onChange(undo.previous);
                setUndo(null);
              }}
            >
              Undo
            </button>
          </p>
        )}
        {sample && folder && (
          <p className="m-0 mt-0.5 text-xs text-[var(--ink-muted)]">
            {sample.scanned} of {sample.found} files were read to draft these rules; the counts are from all{" "}
            {folder.documents.length}.
          </p>
        )}
        {error && (
          <p role="alert" className="m-0 mt-1 text-xs text-[var(--fail)]">
            Couldn&apos;t preview your {uploaded ? "files" : "folder"}: {error}{" "}
            <button type="button" className="cursor-pointer underline" onClick={onRetry}>
              Retry
            </button>
            {saved?.errorAction}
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
          {layoutsOf(draft).length === 0 &&
            (saved ? (
              <div className="rounded-md bg-[var(--warn-soft)] p-2.5 text-xs text-[var(--ink)]">
                <p className="m-0">
                  These rules have no layouts: they read the first column of every table
                  {firstColumn ? `, ${plural(firstColumn.requirement_count, "requirement")} here` : ""}. Cells
                  can&apos;t be picked without layouts, and what is missed isn&apos;t listed.
                </p>
                <div className="mt-2 flex flex-wrap gap-2">{saved.noLayoutsActions}</div>
              </div>
            ) : (
              <div className="rounded-md bg-[var(--warn-soft)] p-2.5 text-xs text-[var(--warn)]">
                No layout is on. With none, the first column of every table is read
                {firstColumn ? `: ${plural(firstColumn.requirement_count, "requirement")}` : ""}.
              </div>
            ))}
          {current &&
            removed.map((l) => (
              <p key={l.id} className="m-0 text-xs text-[var(--warn)]">
                Removed: {l.name ?? l.id}, which read {plural(savedCount(l.id), "requirement")} with the saved rules.
              </p>
            ))}
          {firstColumn && <Examples summary={firstColumn} title="the first column" />}
          {on.map((layout, at) => (
            <LayoutOnCard
              key={layout.id}
              layout={layout}
              first={at === 0}
              current={current}
              savedCount={saved?.layouts && edited ? savedCount(layout.id) : undefined}
              title={plain(layout.title)}
              onOff={() => layout.suggestion && toggle(layout.id, turnOff(draft, layout.suggestion))}
              failed={failed}
              onWrong={
                // Only a table's cells can be picked.
                kinds.get(layout.id) === "table" || kinds.get(layout.id) === "card"
                  ? (row) => setPicking({ document: row.document, reqId: row.id })
                  : undefined
              }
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
            <Empty>{saved ? "Rules without layouts don't list what they miss." : "Turn a layout on to see what it misses."}</Empty>
          ) : missed && missed.total > 0 ? (
            <MissedList list={missed} onPick={pick} />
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
              <MissedList list={otherForm} onPick={pick} />
            </>
          )}

          {tables.length > 0 && (
            <UnreadTables
              tables={tables}
              offered={offered}
              title={(s) => plain(s.label)}
              onGoTo={goTo}
              onPick={pick}
            />
          )}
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
      {picking && (
        <CellPicker
          sourcePath={sourcePath}
          data={draft}
          target={picking}
          onClose={() => setPicking(null)}
          onApply={(data) => {
            setUndo({ previous: draft, applied: data });
            onChange(data);
            setPicking(null);
          }}
        />
      )}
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
  onWrong,
  savedCount,
}: {
  onWrong?: (row: RowOf) => void;
  /** What it read with the saved rules, once they are edited. */
  savedCount?: number;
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
            {current && savedCount !== undefined && savedCount !== (summary?.requirement_count ?? 0) && (
              <span className={cn((summary?.requirement_count ?? 0) < savedCount && "text-[var(--warn)]")}>
                {" "}
                ({savedCount} with the saved rules)
              </span>
            )}
          </p>
          {layout.locked && layout.suggestion && (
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
      {summary && <Examples summary={summary} title={title} onWrong={onWrong} />}
    </Card>
  );
}

function LayoutOffCard({
  suggestion,
  title,
  listed,
  onOn,
}: {
  suggestion: Suggestion;
  title: string;
  /** How many of the unread tables listed it would read. */
  listed: number;
  onOn: () => void;
}) {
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
          {listed > 0 && (
            <p className="m-0 mt-0.5 text-xs text-[var(--ink-muted)]">
              Would read {plural(listed, "table")} listed under &quot;Tables no rule reads&quot;.
            </p>
          )}
          {suggestion.doubt && (
            <p className="m-0 mt-0.5 text-xs text-[var(--ink-faint)]">Unsure: {suggestion.doubt.replaceAll("`", "")}</p>
          )}
        </div>
      </div>
      <Rows rows={suggestion.samples ?? []} />
    </Card>
  );
}

type RowOf = { document: string; id: string };

function Examples({
  summary,
  title,
  onWrong,
}: {
  summary: LayoutSummary;
  title: string;
  onWrong?: (row: RowOf) => void;
}) {
  const [shown, setShown] = useState(EXAMPLES);
  const left = summary.examples.length - shown;
  return (
    <>
      <Rows rows={summary.examples.slice(0, shown)} onWrong={onWrong} />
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
            <Rows rows={summary.long} onWrong={onWrong} />
          </Fold>
        </div>
      )}
    </>
  );
}

function Rows({ rows, onWrong }: { rows: (Schemas["SampleOut"] | Example)[]; onWrong?: (row: RowOf) => void }) {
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
            {onWrong && (
              <PickButton label={`Wrong? Pick the cells of ${row.id} in ${row.document}`} onClick={() => onWrong(row)}>
                Wrong?
              </PickButton>
            )}
          </p>
        </li>
      ))}
    </ul>
  );
}

function PickButton({ label, onClick, children }: { label: string; onClick: () => void; children: ReactNode }) {
  return (
    <button
      type="button"
      aria-label={label}
      className="ml-2 cursor-pointer text-[11px] font-medium text-[var(--accent-ink)] underline"
      onClick={onClick}
    >
      {children}
    </button>
  );
}

function place({ table, heading, column }: Missed): string {
  const under = heading ? ` under “${heading}”` : "";
  return table === null ? `A line${under}` : `Table ${table}${under}, ${column}`;
}

function MissedList({ list, onPick }: { list: Schemas["MissedListOut"]; onPick?: (target: Target) => void }) {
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
              {onPick && m.table !== null && (
                <PickButton
                  label={`Pick the cells of ${m.id} in ${m.document}`}
                  onClick={() => onPick({ document: m.document, table: m.table!, reqId: m.id })}
                >
                  Pick the cells
                </PickButton>
              )}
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
function UnreadTables({
  tables,
  offered,
  title,
  onGoTo,
  onPick,
}: {
  tables: UnreadTable[];
  offered: Map<UnreadTable, Suggestion | undefined>;
  title: (suggestion: Suggestion) => string;
  onGoTo: (suggestion: Suggestion) => void;
  onPick?: (target: Target) => void;
}) {
  const action = (t: UnreadTable) => {
    const suggestion = offered.get(t);
    return suggestion ? (
      <>
        Offered under Not sure as{" "}
        <button type="button" className="cursor-pointer underline" onClick={() => onGoTo(suggestion)}>
          {title(suggestion)}
        </button>
      </>
    ) : (
      onPick && (
      <button
        type="button"
        aria-label={`Use as requirements: table ${t.position} of ${t.document}`}
        className="cursor-pointer font-medium text-[var(--accent-ink)] underline"
        onClick={() => onPick({ document: t.document, table: t.position })}
      >
        Use as requirements
      </button>
      )
    );
  };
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
          <p className="m-0 mt-0.5 text-[11px] break-words text-[var(--ink-muted)]">{action(t)}</p>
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
