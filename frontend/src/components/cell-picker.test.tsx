import { renderToString } from "react-dom/server";
import { describe, expect, it } from "vitest";

import type { Correction, PickTable } from "@/api/configs";
import { Cells, Outcome } from "@/components/cell-picker";

const text = (html: string) => html.replaceAll("<!-- -->", "");

describe("Cells", () => {
  it("names the marked cells", () => {
    const table = {
      rows: [{ row: 0, cells: [{ column: 0, span: 1, text: "FR-1" }, { column: 1, span: 1, text: "<b>Kept</b>" }] }],
      row_count: 9,
    } as unknown as PickTable;

    const html = text(
      renderToString(<Cells table={table} marks={{ id: { row: 0, column: 0 }, text: null }} onPick={() => {}} />),
    );

    expect(html).toContain('aria-pressed="true"');
    expect(html).toContain(">ID</span>");
    expect(html).toContain("&lt;b&gt;Kept&lt;/b&gt;");
    expect(html).toContain("1 of 9 rows.");
  });
});

describe("Outcome", () => {
  it("says a loss first", () => {
    const result = {
      separate: false,
      reads: [],
      changes: {
        gained_count: 0,
        lost_count: 1,
        changed_count: 1,
        documents: 1,
        total: 3,
        gained: [],
        lost: [{ document: "a.docx", id: "FR01", text: "Gone." }],
        changed: [
          {
            before: { document: "a.docx", id: "FR02", text: "Must" },
            after: { document: "a.docx", id: "FR02", text: "Widgets are listed." },
          },
        ],
      },
    } as unknown as Correction;

    const html = text(renderToString(<Outcome result={result} />));

    expect(html.indexOf("would no longer be read")).toBeLessThan(html.indexOf("Gone."));
    expect(html.indexOf("Gone.")).toBeLessThan(html.indexOf("Widgets are listed."));
    expect(html).toContain("Must</del>");
  });
});
