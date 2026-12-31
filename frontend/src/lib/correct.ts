/** Correcting a draft by picking cells (#184): what a pick sends, what its
 * result says, and which unread tables are already offered. */
import type { Correction, PickTable, Suggestion } from "@/api/configs";
import type { Schemas } from "@/api/http";
import { plural } from "@/lib/utils";

/** What the picker was opened on: a table by number, or by an ID in it. */
export type Target = { document: string; table?: number; reqId?: string };

export type Cell = { row: number; column: number };
export type Marks = { id: Cell | null; text: Cell | null };

export const sameCell = (a: Cell | null, b: Cell | null) => a?.row === b?.row && a?.column === b?.column;

/** Where the marks start: a guess in a row that isn't read, else where the
 * layout reads from. */
export function startingMarks(table: PickTable): Marks {
  const id = table.id_guess ?? table.id_cell ?? null;
  // In a table already read, the text stays in the column it is read from: a
  // guess would move it for every table of the layout without being picked.
  const { id_guess: row, text_cell: from } = table;
  const text = table.layout_id && row && from ? { row: row.row, column: from.column } : (table.text_guess ?? from);
  return { id, text: text ?? null };
}

/** The picks to send, or none while there is nothing to change. A new layout
 * needs both cells. A correction sends what moved, and the ID of a row that
 * wasn't read even in its old column, so that the pattern widens to it. */
export function picksToSend(table: PickTable, marks: Marks): { id_cell?: Cell; text_cell?: Cell } | null {
  if (!table.layout_id) {
    return marks.id && marks.text ? { id_cell: marks.id, text_cell: marks.text } : null;
  }
  // Another row of the same column says nothing new.
  const moved = (cell: Cell | null, from: Cell | null | undefined) => cell !== null && cell.column !== from?.column;
  const id = table.id_guess || moved(marks.id, table.id_cell) ? marks.id : null;
  const text = moved(marks.text, table.text_cell) ? marks.text : null;
  if (!id && !text) return null;
  return { ...(id && { id_cell: id }), ...(text && { text_cell: text }) };
}

/** One line for what a change does to the folder. */
export function changeSummary({ changes }: Correction): string {
  const { changed_count: changed, gained_count: gained, lost_count: lost, documents } = changes;
  if (changed + gained + lost === 0) return "Nothing changes in your folder.";
  // The first count says what is being counted.
  const parts = [
    { count: changed, done: "changed" },
    { count: gained, done: "gained" },
    { count: lost, done: "lost" },
  ]
    .filter((part) => part.count > 0)
    .map(({ count, done }, at) => `${at === 0 ? plural(count, "requirement") : count} ${done}`);
  return `${parts.join(", ")} in ${plural(documents, "document")}.`;
}

/** What to say above Apply when a change takes something away or reaches far. */
export function changeWarning({ changes }: Correction): string | null {
  if (changes.lost_count > 0) {
    return `${plural(changes.lost_count, "requirement")} would no longer be read.`;
  }
  return changes.changed_count > 10 && changes.changed_count * 4 > changes.total
    ? `${changes.changed_count} of ${changes.total} requirements would change.`
    : null;
}

/** The cell an arrow key moves to: along the row, or up and down to the cell
 * over the same column. `rows` are the shown rows' cells; null to stay. */
export function cellToward(
  rows: { column: number }[][],
  row: number,
  cell: number,
  key: string,
): [number, number] | null {
  if (key === "ArrowLeft") return cell > 0 ? [row, cell - 1] : null;
  if (key === "ArrowRight") return cell + 1 < rows[row]!.length ? [row, cell + 1] : null;
  const next = key === "ArrowUp" ? row - 1 : key === "ArrowDown" ? row + 1 : row;
  if (next === row || !rows[next]?.length) return null;
  const column = rows[row]![cell]!.column;
  return [next, Math.max(0, rows[next]!.findLastIndex((c) => c.column <= column))];
}

type UnreadTable = Schemas["UnreadTableOut"];
type OffLayout = { kind?: string; id_headers?: string[]; text_headers?: string[] };

/** The first letters of an ID, as the backend groups them. */
const family = (id: string) => id.match(/^[A-Za-z]+/)?.[0].toUpperCase() ?? "";

/** The layout under "Not sure" that would read this table: a table layout whose
 * headers the table has and whose prefixes its IDs have. */
export function offeredBy(table: UnreadTable, off: Suggestion[]): Suggestion | undefined {
  const headers = new Set((table.headers ?? []).map((h) => h.toLowerCase()));
  const has = (names: string[] | undefined) => !names?.length || names.some((n) => headers.has(n.toLowerCase()));
  return off.find((s) => {
    const layout = s.value as OffLayout;
    return (
      layout.kind === "table" &&
      Boolean(layout.id_headers?.length || layout.text_headers?.length) &&
      has(layout.id_headers) &&
      has(layout.text_headers) &&
      table.ids.every((id) => (s.prefixes ?? []).includes(family(id)))
    );
  });
}
