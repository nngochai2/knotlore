/** The preview shows what wasn't read (#182, ADR-0049). */
import { renderToString } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { UnreadPanel } from "@/components/unread-panel";
import type { PreviewResult } from "@/lib/preview-graph";

const table = { position: 3, heading: "Parts", column: 'column "Part"', ids: ["PN-1", "PN-2", "PN-3"], id_count: 5, headers: [] };

const preview = (over: Partial<PreviewResult>) =>
  ({ doc_id: "d", content_hash: "h", entities: [], relationships: [], warnings: [], unread_tables: [], ...over }) as PreviewResult;

const visible = (result: PreviewResult) =>
  renderToString(<UnreadPanel preview={result} />)
    .replaceAll("<!-- -->", "")
    .replace(/<[^>]*>/g, "  ")
    .replaceAll("&quot;", '"');

describe("what a preview didn't read", () => {
  it("shows the document's warnings and its tables to look at", () => {
    const text = visible(preview({ warnings: ["No text for BR-1."], unread_tables: [table] }));
    expect(text).toContain("1 warning, 1 table to look at");
    expect(text).toContain("Warning: No text for BR-1.");
    expect(text).toContain('Table 3 under "Parts", column "Part": PN-1, PN-2, PN-3 and 2 more');
  });

  it("is not there when there is nothing to check", () => {
    expect(visible(preview({}))).toBe("");
  });

  it("names the folder's other documents, not the previewed one twice", () => {
    const folder = {
      documents: ["a.docx", "b.docx"],
      document: "a.docx",
      entity_counts: {},
      layouts: [], missed: { total: 0, items: [] }, other_form: { total: 0, items: [] }, documents_to_check: [
        { document: "a.docx", warnings: ["About a."], unread_tables: [] },
        { document: "b.docx", warnings: ["About b."], unread_tables: [] },
      ],
    };
    const text = visible(preview({ warnings: ["About a."], folder }));
    expect(text).toContain("1 other document to check");
    expect(text).toContain("b.docx");
    expect(text).not.toContain("a.docx");
    expect(text.match(/About a\./g)).toHaveLength(1);
  });
});
