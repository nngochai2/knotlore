import { renderToString } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { LayoutForm, LayoutsSection } from "@/components/layouts-section";
import { ConfirmDialogProvider } from "@/components/confirm-dialog";
import type { Layout } from "@/lib/layouts";

const text = (html: string) => html.replaceAll("<!-- -->", "");
const table = { id: "t", name: "Rows", kind: "table", id_headers: ["ID"], id_pattern: "^FR-(\\d+)$" } as Layout;
const render = (layouts: Layout[]) =>
  text(
    renderToString(
      <ConfirmDialogProvider>
        <LayoutsSection schema={{}} data={{ layouts }} onChange={() => {}} lines={layouts.map((l) => `${l.name}: rows`)} />
      </ConfirmDialogProvider>,
    ),
  );

describe("LayoutsSection", () => {
  it("numbers the layouts and says the order counts", () => {
    const html = render([table, { ...table, id: "u", name: "More" }]);

    expect(html).toContain("first layout in this list");
    expect(html).toContain('aria-label="Move More up"');
    expect(html).not.toContain("(\\d+)");
  });

  it("says what is read with none", () => {
    expect(render([])).toContain("No layouts: the first column of every table is read.");
  });
});

describe("LayoutForm", () => {
  it("shows the pattern only behind Edit the pattern, closed", () => {
    const html = text(
      renderToString(
        <ConfirmDialogProvider>
          <LayoutForm data={{ layouts: [table] }} layout={table} onChange={() => {}} />
        </ConfirmDialogProvider>,
      ),
    );

    expect(html.indexOf("Edit the pattern")).toBeLessThan(html.indexOf("(\\d+)"));
    expect(html).not.toContain("<details open");
    expect(html).toContain("The cell after the ID");
  });
});
