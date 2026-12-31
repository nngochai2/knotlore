import { describe, expect, it } from "vitest";

import type { IdPattern } from "@/api/configs";
import type { ConfigData } from "@/lib/config-settings";
import {
  addLayout,
  addWarning,
  columnBy,
  deleteLayout,
  deleteWarning,
  exampleIds,
  generatedName,
  readsAnyTable,
  layoutList,
  layoutProblem,
  moveLayout,
  updateLayout,
  writesDifferently,
  type Layout,
} from "@/lib/layouts";

const own = { id_pattern: "^(?:FR)\\.?(\\d+)$", id_format: "FR{:03d}", id_flags: "IGNORECASE" };
const everything: Layout[] = [
  { id: "t", name: "Table", kind: "table", id_headers: ["ID", "Ref"], text_column: 3, ...own },
  { id: "n", name: "Numbers", kind: "table", id_column: 2, text_headers: ["Text"] },
  { id: "c", name: "Card", kind: "card", id_labels: ["ID"], text_labels: ["Description", "Statement"], ...own },
  { id: "h", name: "Heading", kind: "heading", ...own },
  { id: "p", name: "Paragraph", kind: "paragraph", reads_on: true, ...own },
];
const data: ConfigData = { name: "Invented", id_pattern: "x", category_signals: [{ id: "cs-1" }], layouts: everything };

describe("editing one setting", () => {
  it("leaves everything else as written", () => {
    for (const layout of everything) {
      const edited = updateLayout(data, layout.id, { name: "Renamed" });
      expect(edited).toEqual({ ...data, layouts: everything.map((l) => (l === layout ? { ...l, name: "Renamed" } : l)) });
      // Saved and read back, it is the same.
      expect(JSON.parse(JSON.stringify(edited))).toEqual(edited);
    }
  });

  it("keeps one way to a column", () => {
    const [byNumber] = layoutList(updateLayout(data, "t", columnBy("id", { column: 1 })));
    expect(byNumber).toMatchObject({ id_column: 1, text_column: 3 });
    expect(byNumber).not.toHaveProperty("id_headers");
    const [byName] = layoutList(updateLayout(data, "t", columnBy("text", { headers: ["Requirement"] })));
    expect(byName).toMatchObject({ text_headers: ["Requirement"] });
    expect(byName).not.toHaveProperty("text_column");
    expect(layoutList(updateLayout(data, "t", columnBy("id", { headers: [] })))[0]).not.toHaveProperty("id_headers");
  });
});

describe("the list", () => {
  it("adds at the end with an id of its own, and a first one", () => {
    const added = layoutList(addLayout(data, "heading", () => 0.5));
    expect(added.slice(0, -1)).toEqual(everything);
    expect(added.at(-1)).toMatchObject({ kind: "heading", name: "New heading layout" });
    expect(layoutList(addLayout({ name: "x" }, "card"))[0]).toMatchObject({ id_labels: ["ID"] });
  });

  it("moves one place, and not past an end", () => {
    expect(layoutList(moveLayout(data, "c", -1)).map((l) => l.id)).toEqual(["t", "c", "n", "h", "p"]);
    expect(moveLayout(data, "t", -1)).toBe(data);
    expect(moveLayout(data, "p", 1)).toBe(data);
  });

  it("takes the key out with the last one", () => {
    const one = { name: "x", layouts: [everything[0]] };
    expect(deleteLayout(one, "t")).toEqual({ name: "x" });
  });
});

it("warns before the first layout turns first-column reading off, and after the last brings it back", () => {
  expect(addWarning({ name: "x" })).toContain("the first column of every table no longer is");
  expect(addWarning(data)).toBeNull();
  expect(deleteWarning({ layouts: [everything[0]] })).toContain("the first column of every table is read instead");
  expect(deleteWarning(data)).not.toContain("first column");
});

it("says what a layout lacks", () => {
  expect(layoutProblem({ id: "c", kind: "card", name: "c", id_labels: [], text_labels: ["T"] })).toContain("the ID");
  expect(layoutProblem({ id: "h", kind: "heading", name: " " })).toBe("Give it a name.");
  expect(layoutProblem(everything[0]!)).toBeNull();
});

it("tells when ids would be written another way", () => {
  const found = { id_format: "FR{:02d}", examples: [{ example: "FR-1", before: "FR01", after: "FR01" }] } as IdPattern;
  expect(writesDifferently("FR{:02d}", found)).toBe(false);
  expect(writesDifferently("{}", found)).toBe(true);
  expect(writesDifferently("FR{:02d}", { ...found, examples: [{ example: "FR-1", before: "FR-1", after: "FR01" }] })).toBe(
    true,
  );
});

describe("a suggested name", () => {
  const suggested = (layout: Layout) => ({ ...layout, name: generatedName(data, layout)! });
  const renamed = (layout: Layout, patch: Partial<Layout>) =>
    layoutList(updateLayout({ id_pattern: "^FR-(\\d+)$", layouts: [layout] }, layout.id, patch))[0]!.name;

  it("follows the headers, and one the user wrote stays", () => {
    const table = suggested({ id: "t", kind: "table", id_headers: ["Ref"], text_headers: ["Detail"] });

    expect(renamed(table, columnBy("id", { headers: ["Code"] }))).toBe(
      'Tables with the ID under "Code" and the text under "Detail"',
    );
    expect(renamed({ ...table, name: "Our tables" }, columnBy("id", { headers: ["Code"] }))).toBe("Our tables");
  });

  it("follows the prefixes and reading on, whatever order they were listed in", () => {
    const lines: Layout = {
      id: "p",
      kind: "paragraph",
      name: "Paragraphs and list items that start with SR, BR",
      id_pattern: "^(?:BR|SR)[-\\s]*\\d+(?:[._‐‑-]\\d+)*[a-z]?$",
    };

    expect(renamed(lines, { reads_on: true })).toBe(
      "Paragraphs and list items that start with BR, SR, with what is below them",
    );
    expect(renamed(lines, { id_pattern: "^UC-(\\d+)$" })).toBe("Paragraphs and list items that start with UC");
  });
});

it("gives one ID of each kind a pattern reads, as wide as they are written", () => {
  expect(exampleIds("^(?P<prefix>FR|BR)-(?P<number>\\d+)$", "{prefix}{number:03d}")).toBe("FR-001, BR-001");
  expect(exampleIds("^(?:REQ)[-.\\s]*\\d+(?:[._‐‑-]\\d+)*[a-z]?$", "{}")).toBe("REQ-1.1");
  expect(exampleIds("^\\d+(?:\\.\\d+){2,}$", "{}")).toBe("");
});

it("knows a table layout that names no header", () => {
  expect(readsAnyTable({ id: "t", kind: "table", id_column: 2 })).toBe(true);
  expect(readsAnyTable(everything[0]!)).toBe(false);
});

describe("a pattern for simple IDs and unusual ones (#208)", () => {
  const one = String.raw`^(?:FR[-\s]*(\d{1,6})|(?:FR)[-\.\s]*\d+(?:[._‐‑-]\d+)*[a-z]?)$`;
  const several = String.raw`^(?:(?P<prefix>BR|FR)[-\s]*(?P<number>\d{1,6})|(?:FR\-APP|FR)[-\s]*\d+(?:[._‐‑-]\d+)*[a-z]?)$`;

  it("starts the example box with one ID of each kind", () => {
    expect(exampleIds(one, "FR{:02d}")).toBe("FR-01, FR-1.1");
    expect(exampleIds(several, "{prefix}{number:02d}")).toBe("BR-01, FR-01, FR-APP-1.1, FR-1.1");
  });

  it("still knows a generated name", () => {
    const layout = { id: "ly-p", kind: "paragraph" as const, name: "Paragraphs and list items that start with FR", id_pattern: one };
    const data = { id_pattern: one, layouts: [layout] };

    expect(generatedName(data, layout)).toBe(layout.name);
    expect(updateLayout(data, "ly-p", { reads_on: true }).layouts).toMatchObject([
      { name: "Paragraphs and list items that start with FR, with what is below them" },
    ]);
  });
});
