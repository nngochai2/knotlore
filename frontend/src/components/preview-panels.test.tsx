/** The preview's table and inspect panel name types plainly (#155). */
import { renderToString } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { InspectPanel, TableDrawer } from "@/components/preview-panels";
import { toPreviewGraph, type PreviewResult } from "@/lib/preview-graph";

const entity = { id: "n1", type: "BUSINESS_TERM", name: "Invoice", origin: "explicit", rule_id: null, properties: {} };
const result = {
  doc_id: "d",
  content_hash: "h",
  entities: [entity],
  relationships: [
    { from_id: "n1", type: "DEPENDS_ON", to_id: "n2", origin: "explicit", rule_id: null, properties: {} },
  ],
} as unknown as PreviewResult;

const visible = (element: React.ReactElement) =>
  renderToString(element)
    .replaceAll("<!-- -->", "")
    .replace(/<[^>]*>/g, "  ");

describe("the preview's panels", () => {
  const graph = toPreviewGraph(result);

  it("names types in the table", () => {
    const table = visible(<TableDrawer preview={result} open onToggle={() => {}} />);
    expect(table).toContain("Business term");
    expect(table).toContain("depends on");
    expect(table).not.toMatch(/BUSINESS_TERM|DEPENDS_ON/);
  });

  it("names types when a node or edge is inspected", () => {
    const node = visible(<InspectPanel selection={{ kind: "node", node: graph.nodes[0]! }} onClose={() => {}} />);
    expect(node).toContain("Business term");
    expect(node).not.toContain("BUSINESS_TERM");
    const edge = visible(<InspectPanel selection={{ kind: "edge", edge: graph.edges[0]! }} onClose={() => {}} />);
    expect(edge).toContain("depends on");
    expect(edge).not.toContain("DEPENDS_ON");
  });
});
