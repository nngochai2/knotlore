import cytoscape from "cytoscape";
import { describe, expect, it } from "vitest";

import { edgeNameShown, graphStyle, syncEdgeNames } from "@/lib/graph-style";

function drawn() {
  const cy = cytoscape({
    headless: true,
    styleEnabled: true,
    elements: [
      { group: "nodes", data: { id: "a" } },
      { group: "nodes", data: { id: "b" } },
      { group: "nodes", data: { id: "c" } },
      { group: "nodes", data: { id: "d" } },
      { group: "edges", data: { id: "ab", source: "a", target: "b", label: "LINKS_TO" } },
      { group: "edges", data: { id: "bc", source: "b", target: "c", label: "LINKS_TO" } },
      { group: "edges", data: { id: "cd", source: "c", target: "d", label: "LINKS_TO" } },
    ],
    style: graphStyle(() => "#000"),
  });
  const labelOf = (id: string): string => cy.getElementById(id).style("label") as string;
  return { cy, labelOf };
}

describe("edgeNameShown", () => {
  it("shows every name while names are on", () => {
    expect(edgeNameShown({ showNames: true, chosen: false })).toBe(true);
  });

  it("hides a name while names are off", () => {
    expect(edgeNameShown({ showNames: false, chosen: false })).toBe(false);
  });

  it("still shows the name of a chosen edge while names are off", () => {
    expect(edgeNameShown({ showNames: false, chosen: true })).toBe(true);
  });
});

describe("syncEdgeNames", () => {
  it("keeps names hidden when the stylesheet is replaced to recolour (#140)", () => {
    const { cy, labelOf } = drawn();
    syncEdgeNames(cy, false);
    cy.getElementById("bc").addClass("chosen");
    syncEdgeNames(cy, false);

    cy.style(graphStyle(() => "#fff"));

    expect(["ab", "bc", "cd"].map((id) => labelOf(id))).toEqual(["", "LINKS_TO", ""]);
  });

  it("shows every edge's name when names are on", () => {
    const { cy, labelOf } = drawn();

    syncEdgeNames(cy, true);

    expect(["ab", "bc", "cd"].map((id) => labelOf(id))).toEqual(["LINKS_TO", "LINKS_TO", "LINKS_TO"]);
  });

  it("hides every edge's name when names are off, and leaves node names", () => {
    const { cy, labelOf } = drawn();
    cy.getElementById("a").data("label", "Alpha");

    syncEdgeNames(cy, false);

    expect(["ab", "bc", "cd"].map((id) => labelOf(id))).toEqual(["", "", ""]);
    expect(labelOf("a")).toBe("Alpha");
  });

  it("shows the selected edge's name while names are off", () => {
    const { cy, labelOf } = drawn();
    cy.getElementById("bc").addClass("chosen");

    syncEdgeNames(cy, false);

    expect(["ab", "bc", "cd"].map((id) => labelOf(id))).toEqual(["", "LINKS_TO", ""]);
  });

  it("shows the names of the edges of a selected node while names are off", () => {
    const { cy, labelOf } = drawn();
    cy.getElementById("b").addClass("chosen");

    syncEdgeNames(cy, false);

    expect(["ab", "bc", "cd"].map((id) => labelOf(id))).toEqual(["LINKS_TO", "LINKS_TO", ""]);
  });

  it("follows a selection that changes, and a toggle back on", () => {
    const { cy, labelOf } = drawn();
    syncEdgeNames(cy, false);
    cy.getElementById("d").addClass("chosen");
    syncEdgeNames(cy, false);
    expect(["ab", "bc", "cd"].map((id) => labelOf(id))).toEqual(["", "", "LINKS_TO"]);

    cy.getElementById("d").removeClass("chosen");
    syncEdgeNames(cy, false);
    expect(["ab", "bc", "cd"].map((id) => labelOf(id))).toEqual(["", "", ""]);

    syncEdgeNames(cy, true);
    expect(["ab", "bc", "cd"].map((id) => labelOf(id))).toEqual(["LINKS_TO", "LINKS_TO", "LINKS_TO"]);
  });

  it("treats Cytoscape's own selection, as the Rules preview uses, as chosen", () => {
    const { cy, labelOf } = drawn();
    cy.getElementById("ab").select();

    syncEdgeNames(cy, false);

    expect(["ab", "bc", "cd"].map((id) => labelOf(id))).toEqual(["LINKS_TO", "", ""]);
  });
});
