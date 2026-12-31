/** The review of a suggested Word draft (#184), rendered to HTML: the tests
 * have no DOM. Turning layouts off and on is tested in `lib/review.test.ts`. */
import { renderToString } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { DraftReview } from "@/components/draft-review";

const layout = { id: "ly-a", name: "Tables", kind: "table", id_pattern: String.raw`^(?P<prefix>BR|FR)-(?P<number>\d+)$` };
const suggestion = {
  id: "layout:ly-a",
  label: "Table layout: IDs in ID, text in Requirement",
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

  it("says the counts are being updated", () => {
    expect(render({ current: false })).toContain("Updating counts…");
  });
});
