/** No raw kg-schema constant reaches the Graph page (#163): node and edge
 * types are shown by their plain names, as the Rules pages show them (#155).
 * The API and the graph keep the constants.
 *
 * The page is rendered to HTML, as the tests have no DOM. Radix draws a
 * closed dropdown's choices nowhere, so `Select` is stood in for by plain
 * elements that keep each choice's value and text. */
import { renderToString } from "react-dom/server";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { beforeEach, describe, expect, it, vi } from "vitest";

import openapi from "../../openapi.json";
import { ConfirmDialogProvider } from "@/components/confirm-dialog";
import { SearchResults } from "@/components/graph-panels";
import fixture from "@/lib/config-schemas.fixture.json";
import { edgeData, edgeSentence } from "@/lib/graph-view";
import { pageState } from "@/lib/page-state";
import { Graph } from "@/pages/Graph";

vi.mock("@/components/ui/select", () => {
  type Props = { children?: React.ReactNode };
  const Pass = ({ children }: Props) => <>{children}</>;
  return {
    Select: Pass,
    SelectTrigger: Pass,
    SelectValue: () => null,
    SelectContent: Pass,
    SelectItem: ({ value, children }: Props & { value: string }) => <option value={value}>{children}</option>,
  };
});

// kg-schema's types, from the copies the frontend holds: the image build has
// no kg-schema folder, and backend tests keep both in step with it.
const { subfolder_type_map } = fixture.obsidian.schema.properties;
const schema = {
  entity_types: Object.keys(subfolder_type_map.additionalProperties["x-value-text"]),
  relationship_types: openapi.components.schemas.CreateRelationshipRequest.properties.type.enum,
};

const constants = [...schema.entity_types, ...schema.relationship_types];
const raw = (text: string) => constants.filter((c) => new RegExp(`(?<![\\w])${c}(?![\\w])`).test(text));

const nodes = schema.entity_types.map((type, i) => ({
  id: `n${i}`,
  name: `item ${i}`,
  type,
  origin: "extracted",
  rule_id: null,
  source_doc: null,
  properties: {},
}));
const edges = schema.relationship_types.map((type, i) => ({
  id: `e${i}`,
  from_id: "n0",
  to_id: "n1",
  type,
  origin: "extracted",
  rule_id: null,
  source_doc: null,
  source_label: null,
  properties: {},
}));

const html = () =>
  renderToString(
    <QueryClientProvider client={new QueryClient()}>
      <ConfirmDialogProvider>
        <Graph />
      </ConfirmDialogProvider>
    </QueryClientProvider>,
  ).replaceAll("<!-- -->", "");

/** What a reader sees: the text between the tags. */
const visible = () => html().replace(/<[^>]*>/g, "  ");

beforeEach(() => {
  pageState.set("graph.view", { nodes, edges });
  pageState.set("graph.selectedNodes", []);
  pageState.set("graph.selectedEdge", null);
});

describe("the Graph page", () => {
  it("names every type plainly in the legend", () => {
    expect(raw(visible())).toEqual([]);
    expect(visible()).toContain("Business term");
  });

  it("names a selected node's type plainly", () => {
    for (const node of nodes) {
      pageState.set("graph.selectedNodes", [node.id]);
      expect(raw(visible())).toEqual([]);
    }
  });

  it("names a selected edge's type plainly, in its panel and the retype dropdown", () => {
    for (const edge of edges) {
      pageState.set("graph.selectedEdge", edge.id);
      expect([edge.type, raw(visible())]).toEqual([edge.type, []]);
    }
    expect(visible()).toContain("depends on");
  });

  it("keeps the constants as the dropdown's values, so writes send them", () => {
    pageState.set("graph.selectedEdge", "e0");
    const values = [...html().matchAll(/<option value="([^"]*)"/g)].map((m) => m[1]);
    expect(values).toEqual(schema.relationship_types);
  });
});

// What the canvas, a search and the delete dialog show only in a browser.
describe("the Graph page's browser-only text", () => {
  it("labels the canvas's edges plainly, keeping their ids and ends", () => {
    expect(raw(edges.map((e) => edgeData(e).label).join(" | "))).toEqual([]);
    expect(edgeData(edges[0]!)).toEqual({ id: "e0", source: "n0", target: "n1", label: "depends on" });
  });

  it("names types plainly in search results", () => {
    const text = renderToString(<SearchResults nodes={nodes} onPick={() => {}} />).replace(/<[^>]*>/g, "  ");
    expect(raw(text)).toEqual([]);
    expect(text).toContain("Business term");
  });

  it("names the type plainly when asking to delete an edge", () => {
    expect(edgeSentence("A", edges[0]!, "B")).toBe("A depends on B");
  });
});
