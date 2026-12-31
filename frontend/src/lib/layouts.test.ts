import { describe, expect, it } from "vitest";

import type { IdPattern } from "@/api/configs";
import type { ConfigData } from "@/lib/config-settings";
import {
  addLayout,
  addWarning,
  columnBy,
  deleteLayout,
  deleteWarning,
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
