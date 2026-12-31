import { describe, expect, it } from "vitest";

import type { Correction, PickTable, Suggestion } from "@/api/configs";
import { cellToward, changeSummary, changeWarning, offeredBy, picksToSend, startingMarks } from "@/lib/correct";

const table = {
  document: "a.docx",
  table: 1,
  heading: "",
  rows: [],
  row_count: 3,
  layout_id: "ly-a",
  id_cell: { row: 1, column: 0 },
  text_cell: { row: 1, column: 1 },
} as unknown as PickTable;

const changes = (over: Partial<Correction["changes"]>) =>
  ({ changes: { gained_count: 0, lost_count: 0, changed_count: 0, documents: 0, total: 40, ...over } }) as Correction;

describe("picksToSend", () => {
  it("sends only the cell that moved to another column", () => {
    const marks = startingMarks(table);
    expect(picksToSend(table, marks)).toBeNull();
    expect(picksToSend(table, { ...marks, text: { row: 2, column: 1 } })).toBeNull();
    expect(picksToSend(table, { ...marks, text: { row: 1, column: 2 } })).toEqual({ text_cell: { row: 1, column: 2 } });
  });

  it("sends the ID of a row that wasn't read, even in the same column", () => {
    const missed = { ...table, id_guess: { row: 2, column: 0 }, text_guess: { row: 2, column: 2 } };
    // The text stays where the layout reads it, however long another cell is.
    expect(startingMarks(missed).text).toEqual({ row: 2, column: 1 });
    expect(picksToSend(missed, startingMarks(missed))).toEqual({ id_cell: { row: 2, column: 0 } });
  });

  it("needs both cells for a new layout", () => {
    const unread = { ...table, layout_id: null, id_cell: null, text_cell: null };
    expect(picksToSend(unread, { id: { row: 1, column: 0 }, text: null })).toBeNull();
  });
});

describe("what a change says", () => {
  it("counts what changes, is gained and is lost", () => {
    expect(changeSummary(changes({ changed_count: 43, gained_count: 2, lost_count: 1, documents: 3 }))).toBe(
      "43 requirements changed, 2 gained, 1 lost in 3 documents.",
    );
    expect(changeSummary(changes({ gained_count: 6, documents: 1 }))).toBe("6 requirements gained in 1 document.");
    expect(changeSummary(changes({}))).toBe("Nothing changes in your folder.");
  });

  it("warns of a loss, or of many changes", () => {
    expect(changeWarning(changes({ lost_count: 1 }))).toBe("1 requirement would no longer be read.");
    expect(changeWarning(changes({ changed_count: 30 }))).toBe("30 of 40 requirements would change.");
    expect(changeWarning(changes({ changed_count: 3 }))).toBeNull();
  });
});

describe("cellToward", () => {
  const rows = [[{ column: 0 }, { column: 1 }, { column: 2 }], [{ column: 0 }, { column: 2 }]];

  it("moves along a row and to the cell over the same column", () => {
    expect(cellToward(rows, 0, 0, "ArrowRight")).toEqual([0, 1]);
    expect(cellToward(rows, 0, 1, "ArrowDown")).toEqual([1, 0]);
    expect(cellToward(rows, 1, 1, "ArrowUp")).toEqual([0, 2]);
    expect(cellToward(rows, 0, 0, "ArrowUp")).toBeNull();
    expect(cellToward(rows, 0, 0, "Enter")).toBeNull();
  });
});

describe("offeredBy", () => {
  const off = [
    { value: { kind: "table", id_headers: ["Code"], text_headers: ["Feature"] }, prefixes: ["FE"] },
  ] as unknown as Suggestion[];
  const unread = { position: 1, heading: "", column: "", ids: ["FE-1"], id_count: 1, headers: ["code", "Feature"] };

  it("matches the headers and the prefixes", () => {
    expect(offeredBy(unread, off)).toBe(off[0]);
    expect(offeredBy({ ...unread, ids: ["CHG-1"] }, off)).toBeUndefined();
    expect(offeredBy({ ...unread, headers: ["Code", "Name"] }, off)).toBeUndefined();
  });
});
