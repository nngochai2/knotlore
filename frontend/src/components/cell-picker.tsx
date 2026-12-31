/** Picking the cell with the ID and the one with the text in a table of the
 * user's folder (#184), and seeing what that changes before accepting it. The
 * same dialog corrects a layout and makes one from a table nothing reads.
 *
 * Every change is asked of the backend and nothing is saved. Cell text comes
 * from the user's documents and is shown as plain text. */
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";

import {
  configErrorMessage,
  correctByExample,
  tableToPickFrom,
  type ConfigData,
  type Correction,
  type PickTable,
} from "@/api/configs";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import {
  cellToward,
  changeSummary,
  changeWarning,
  picksToSend,
  sameCell,
  startingMarks,
  type Cell,
  type Marks,
  type Target,
} from "@/lib/correct";
import { cn, plural } from "@/lib/utils";

export function CellPicker({
  sourcePath,
  data,
  target,
  onApply,
  onClose,
}: {
  sourcePath: string;
  /** The draft as it is now. */
  data: ConfigData;
  target: Target;
  onApply: (data: ConfigData) => void;
  onClose: () => void;
}) {
  const [picked, setPicked] = useState<Marks | null>(null);
  const [marking, setMarking] = useState<keyof Marks>("id");
  const [prefixes, setPrefixes] = useState<string[]>([]);
  const table = useQuery({
    queryKey: ["configs", "correct", "table", sourcePath, data, target],
    queryFn: () =>
      tableToPickFrom({
        source_path: sourcePath,
        data,
        document: target.document,
        table: target.table,
        req_id: target.reqId,
      }),
    retry: false,
  });
  // What had the focus when this opened: it goes back there, and to the
  // headline if a change took that away.
  const [opener] = useState(() => document.activeElement as HTMLElement | null);
  const marks = picked ?? (table.data ? startingMarks(table.data) : { id: null, text: null });
  const picks = table.data ? picksToSend(table.data, marks) : null;
  // Keyed by everything that was picked, so an answer is only ever shown for it.
  const change = useQuery({
    queryKey: ["configs", "correct", sourcePath, data, target, picks, prefixes],
    queryFn: () =>
      correctByExample({
        source_path: sourcePath,
        data,
        document: target.document,
        table: table.data!.table,
        ...picks,
        prefixes,
      }),
    enabled: picks !== null,
    retry: false,
  });
  const result = picks ? change.data : undefined;
  // The list of other prefixes stays while a tick on it is counted: it depends
  // only on the picked cells, and unmounting it would lose the focus.
  const picksKey = JSON.stringify(picks);
  const [listed, setListed] = useState<{ key: string; others: NonNullable<Correction["other_prefixes"]> } | null>(null);
  if (result && (listed?.key !== picksKey || listed.others !== result.other_prefixes)) {
    setListed({ key: picksKey, others: result.other_prefixes ?? [] });
  }
  const others = listed?.key === picksKey ? listed.others : [];
  const isNew = table.data ? !table.data.layout_id : false;

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent
        className="flex max-w-3xl flex-col gap-3 p-4"
        onCloseAutoFocus={(event) => {
          event.preventDefault();
          (opener?.isConnected ? opener : document.getElementById("review-headline"))?.focus();
        }}
      >
        <DialogTitle className="text-base">
          {isNew ? "Use as requirements" : "Pick the right cells"}
        </DialogTitle>
        <DialogDescription className="text-xs break-words">
          {target.document}
          {table.data && ` · Table ${table.data.table}`}
          {table.data?.heading && ` under “${table.data.heading}”`}.{" "}
          {isNew
            ? "Pick the cell with the ID and the cell with the text."
            : "Pick where the ID or the text is. The change applies to every table read the same way."}
        </DialogDescription>
        {table.error && (
          <p role="alert" className="m-0 text-xs text-[var(--fail)]">
            {configErrorMessage(table.error)}
          </p>
        )}
        {!table.data && !table.error && <p className="m-0 text-xs text-[var(--ink-muted)]">Reading the table…</p>}
        {table.data && (
          <>
            <div role="group" aria-label="Cell to pick" className="flex gap-2">
              {(["id", "text"] as const).map((mark) => (
                <Button
                  key={mark}
                  size="sm"
                  variant={marking === mark ? "default" : "outline"}
                  aria-pressed={marking === mark}
                  onClick={() => setMarking(mark)}
                >
                  {mark === "id" ? "Pick the ID" : "Pick the text"}
                </Button>
              ))}
            </div>
            <Cells
              table={table.data}
              marks={marks}
              onPick={(cell) => {
                setPicked({ ...marks, [marking]: cell });
                if (marking === "id") setMarking("text");
              }}
            />
          </>
        )}

        <div aria-live="polite" className="flex flex-col gap-2 text-xs">
          {picks && change.isFetching && table.data && (
            // The first change in a folder waits for every document to be read.
            <p className="m-0 text-[var(--ink-muted)]">
              Reading {plural(table.data.document_count, "document")} and counting what changes…
            </p>
          )}
          {picks && change.error && (
            <p role="alert" className="m-0 text-[var(--fail)]">
              {configErrorMessage(change.error)}
            </p>
          )}
          {result && <Outcome result={result} />}
          {result && result.reads.length === 0 && (
            <p className="m-0 text-[var(--warn)]">Nothing would be read from this table.</p>
          )}
          {others.length > 0 && (
            <fieldset className="m-0 border-0 p-0">
              <legend className="mb-1 font-semibold">Other IDs under the same headers</legend>
              {others.map((other) => (
                <label key={other.prefix} className="flex cursor-pointer items-center gap-2 py-0.5">
                  <Checkbox
                    checked={prefixes.includes(other.prefix)}
                    onCheckedChange={(value) =>
                      setPrefixes(
                        value === true ? [...prefixes, other.prefix] : prefixes.filter((p) => p !== other.prefix),
                      )
                    }
                  />
                  <span>
                    {other.prefix}: {plural(other.count, "row")}, such as {other.example}
                  </span>
                </label>
              ))}
            </fieldset>
          )}
        </div>

        <div className="flex justify-end gap-2">
          <Button size="sm" variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button size="sm" disabled={!result} onClick={() => result && onApply(result.data)}>
            Apply
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}

/** The table's rows, with the two marked cells named. */
export function Cells({ table, marks, onPick }: { table: PickTable; marks: Marks; onPick: (cell: Cell) => void }) {
  return (
    <div className="max-h-[40dvh] overflow-auto rounded-md border border-[var(--border)]">
      <table
        className="w-full border-collapse text-xs"
        aria-label="The table's cells. Arrow keys move between them."
        onKeyDown={(event) => {
          const at = (event.target as HTMLElement).dataset;
          if (at.row === undefined) return;
          const to = cellToward(table.rows.map((r) => r.cells), Number(at.row), Number(at.cell), event.key);
          if (!to) return;
          event.preventDefault();
          event.currentTarget.querySelector<HTMLElement>(`[data-row="${to[0]}"][data-cell="${to[1]}"]`)?.focus();
        }}
      >
        <tbody>
          {table.rows.map((row, at) => (
            <tr key={row.row} className={cn(at > 0 && row.row > table.rows[at - 1]!.row + 1 && "border-t-4 border-double")}>
              {row.cells.map((cell, index) => {
                const here = { row: row.row, column: cell.column };
                const names = [sameCell(marks.id, here) && "ID", sameCell(marks.text, here) && "Text"].filter(Boolean);
                return (
                  <td
                    key={cell.column}
                    colSpan={cell.span}
                    className={cn(
                      "border border-[var(--border)] p-0 align-top first:sticky first:left-0 first:bg-[var(--surface)]",
                      names.length > 0 &&
                        "bg-[var(--ok-soft)] first:bg-[var(--ok-soft)] outline-2 -outline-offset-2 outline-[var(--accent-ink)]",
                    )}
                  >
                    <button
                      type="button"
                      data-row={at}
                      data-cell={index}
                      aria-pressed={names.length > 0}
                      className="block h-full w-full min-w-20 cursor-pointer px-2 py-1 text-left break-words"
                      onClick={() => onPick(here)}
                    >
                      {names.length > 0 && (
                        <span className="block text-[10px] font-semibold uppercase">{names.join(" and ")}</span>
                      )}
                      <span className="line-clamp-3 max-w-prose">{cell.text || " "}</span>
                    </button>
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
      {table.row_count > table.rows.length && (
        <p className="m-0 p-2 text-[11px] text-[var(--ink-faint)]">
          {table.rows.length} of {table.row_count} rows.
        </p>
      )}
    </div>
  );
}

/** What the change does: the warning first, then the losses, changes and gains. */
export function Outcome({ result }: { result: Correction }) {
  const warning = changeWarning(result);
  const { lost, changed, gained } = result.changes;
  return (
    <>
      {warning && <p className="m-0 rounded-md bg-[var(--warn-soft)] p-2 font-semibold text-[var(--warn)]">{warning}</p>}
      <p className="m-0 text-[var(--ink)]">{changeSummary(result)}</p>
      {result.separate && (
        <p className="m-0 text-[var(--ink-muted)]">
          That column has no header, so this table gets a layout of its own.
        </p>
      )}
      <Examples title="Lost" rows={lost.map((r) => ({ key: `${r.document}|${r.id}`, id: r.id, text: r.text }))} />
      <Examples
        title="Changed"
        rows={changed.map(({ before, after }) => ({
          key: `${before.document}|${before.id}`,
          id: before.id === after.id ? after.id : `${before.id} → ${after.id}`,
          before: before.text,
          text: after.text,
        }))}
      />
      <Examples title="Gained" rows={gained.map((r) => ({ key: `${r.document}|${r.id}`, id: r.id, text: r.text }))} />
    </>
  );
}

function Examples({ title, rows }: { title: string; rows: { key: string; id: string; text: string; before?: string }[] }) {
  if (rows.length === 0) return null;
  return (
    <div>
      <p className="m-0 font-semibold text-[var(--ink-muted)]">{title}</p>
      <ul className="m-0 list-none p-0">
        {rows.map((row) => (
          <li key={row.key} className="border-t border-[var(--border)] py-1 break-words">
            <span className="mr-1.5 font-semibold">{row.id}</span>
            {row.before !== undefined && row.before !== row.text && (
              <>
                <del className="text-[var(--ink-faint)]">{row.before}</del>{" "}
              </>
            )}
            {row.text}
          </li>
        ))}
      </ul>
    </div>
  );
}
