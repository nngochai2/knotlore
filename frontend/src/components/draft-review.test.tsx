/** The review of a suggested Word draft (#184), rendered to HTML: the tests
 * have no DOM. Turning layouts off and on is tested in `lib/review.test.ts`. */
import { renderToString } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { DraftReview } from "@/components/draft-review";

const layout = { id: "ly-a", name: "Tables", kind: "table", id_pattern: String.raw`^(?P<prefix>BR|FR)-(?P<number>\d+)$` };
const suggestion = {
  id: "layout:ly-a",
  label: 'Tables with the ID under "ID" and the text under "Requirement"',
  evidence: "",
  applied: true,
  path: ["layouts"],
  value: layout,
  sample_count: 2,
  samples: [],
  prefixes: ["FR"],
  doubt: "",
  likely: true,
};
const unsure = {
  ...suggestion,
  id: "layout:ly-b",
  label: "Paragraphs that start with QA",
  applied: false,
  value: { id: "ly-b", kind: "paragraph" },
  sample_count: 12,
  prefixes: ["QA"],
  samples: [{ id: "QA-1", text: "<b>Kiosk</b> prints.", words: 2, document: "b.docx" }],
};
const example = { id: "FR-1", text: "The kiosk prints a ticket.", words: 5, document: "a.docx", long: false };
const preview = {
  doc_id: "d",
  content_hash: "h",
  entities: [],
  relationships: [],
  warnings: [],
  unread_tables: [],
  folder: {
    document: "a.docx",
    documents: ["a.docx", "b.docx"],
    entity_counts: { REQUIREMENT: 7 },
    documents_to_check: [],
    layouts: [{ id: "ly-a", requirement_count: 7, document_count: 2, examples: [example], long_count: 0, long: [] }],
    missed: {
      total: 1,
      items: [{ id: "BR-4", text: "Stock is kept.", words: 3, document: "b.docx", table: 2, heading: "Stock", column: 'column "Ref"' }],
    },
    other_form: { total: 0, items: [] },
  },
};

function render(more: Partial<Parameters<typeof DraftReview>[0]> = {}) {
  return renderToString(
    <DraftReview
      sourcePath="/specs"
      schema={{}}
      drafted={{ layouts: [layout] }}
      draft={{ layouts: [layout] }}
      onChange={() => {}}
      suggestions={[suggestion, unsure]}
      unmapped={[]}
      sample={{ scanned: 1, found: 2 }}
      preview={preview}
      current
      error={null}
      onRetry={() => {}}
      {...more}
    />,
  ).replaceAll("<!-- -->", "");
}

describe("the review of a suggested draft", () => {
  it("shows what was read and what looks missed, and no pattern", () => {
    const html = render();
    expect(html).toContain("7 requirements from 2 documents · 1 looks missed");
    expect(html).toContain("1 layout to decide on");
    expect(html).toContain("The kiosk prints a ticket.");
    expect(html).toContain("Table 2 under “Stock”, column &quot;Ref&quot;");
    expect(html).toContain("1 of 2 files were read to draft these rules");
    expect(html).not.toContain("(?P");
  });

  it("shows an unsure layout's sample rows and count, as plain text", () => {
    const html = render();
    expect(html).toContain("About 12 in the sample · QA");
    expect(html).toContain("&lt;b&gt;Kiosk&lt;/b&gt; prints.");
  });

  it("opens the five tables with the most IDs that no rule reads", () => {
    const table = (position: number, id_count: number) => ({
      position,
      heading: "Features",
      column: 'column "Ref"',
      ids: [`FE-${position}`],
      id_count,
      headers: ["Ref"],
    });
    const unread = [1, 2, 3, 4, 5, 6].map((n) => table(n, n));
    const folder = { ...preview.folder, documents_to_check: [{ document: "a.docx", warnings: [], unread_tables: unread }] };
    const html = render({ preview: { ...preview, folder } });
    expect(html).toContain("1 looks missed, 6 tables to look at");
    expect(html).toContain("Tables no rule reads: are these requirements?");
    expect(html.indexOf("FE-6")).toBeLessThan(html.indexOf("FE-2"));
    expect(html.indexOf("FE-1")).toBeGreaterThan(html.indexOf("1 more"));
  });

  it("counts IDs in a different form as missed, without an all-clear", () => {
    const other = { id: "FR-1.2", text: "Sorted.", words: 1, document: "a.docx", table: 1, heading: "", column: "column 1" };
    const folder = { ...preview.folder, missed: { total: 0, items: [] }, other_form: { total: 1, items: [other] } };
    const html = render({ preview: { ...preview, folder } });
    expect(html).toContain("1 looks missed");
    expect(html).toContain("Looks missed (1)");
    expect(html).not.toContain("Nothing looks missed");
  });

  it("says the counts are being updated", () => {
    expect(render({ current: false })).toContain("Updating counts…");
  });
});

describe("the review of saved rules", () => {
  const saved = (count: number) => ({ layouts: [{ ...preview.folder.layouts[0]!, requirement_count: count }] });
  const review = { suggestions: [], sample: null };

  it("has no Not sure list, and names no saved count until the rules are edited", () => {
    const html = render({ ...review, saved: saved(7) });
    expect(html).toContain("7 requirements from 2 documents");
    expect(html).not.toContain("with the saved rules");
    expect(html).not.toContain("Not sure");
  });

  it("shows what edited rules read next to the saved ones, in all and per layout", () => {
    const html = render({ ...review, saved: saved(9), draft: { layouts: [{ ...layout, name: "Rows" }] } });
    expect(html).toContain("7 requirements (9 with the saved rules) from 2 documents");
    expect(html).toContain("(9 with the saved rules)</span>");
    expect(html).toContain('class="text-[var(--warn)]"');
  });

  it("doesn't call a renamed layout removed, and warns only about fewer", () => {
    const renamed = { layouts: [{ ...layout, name: "Rows" }] };
    const more = render({ ...review, saved: saved(3), draft: renamed });
    expect(more).not.toContain("Removed:");
    expect(more).toMatch(/<span class="">\s*\(3 with the saved rules\)/);
    expect(render({ ...review, saved: saved(9), draft: renamed })).toMatch(
      /<span class="text-\[var\(--warn\)\]">\s*\(9 with/,
    );
  });

  it("says what a removed layout read", () => {
    const html = render({ ...review, saved: saved(9), drafted: { layouts: [layout] }, draft: {} });
    expect(html).toContain("Removed: Tables, which read 9 requirements with the saved rules.");
  });

  it("offers no picking for rules without layouts, and a way on", () => {
    const table = { position: 1, heading: "", column: "column 1", ids: ["FE-1"], id_count: 1, headers: [] };
    const folder = {
      ...preview.folder,
      layouts: [{ ...preview.folder.layouts[0]!, id: "id-pattern-match" }],
      documents_to_check: [{ document: "a.docx", warnings: [], unread_tables: [table] }],
    };
    const html = render({
      ...review,
      drafted: {},
      draft: {},
      preview: { ...preview, folder },
      saved: { layouts: folder.layouts, noLayoutsActions: <button>Suggest rules from this folder</button> },
    });
    expect(html).toContain("These rules have no layouts");
    expect(html).toContain("Suggest rules from this folder");
    expect(html).toContain("FE-1");
    expect(html).not.toContain("Use as requirements");
    expect(html).not.toContain("Wrong?");
  });
});
