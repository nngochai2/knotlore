/** The Rules page's read-only preview graph (#11), drawn with Cytoscape.js
 * (ADR-0042). Edges follow ADR-0017; stub nodes, endpoints the sample
 * didn't produce, are muted with a dotted outline. Clicking a node or edge
 * selects it; clicking the background clears the selection. It's laid out
 * to fill its box, and again whenever that box changes size (#79). */
import { useEffect, useRef } from "react";
import cytoscape from "cytoscape";

import { graphStyle, onColorSchemeChange, syncEdgeNames, themeColors } from "@/lib/graph-style";
import { edgeStyle, type PreviewEdge, type PreviewGraph, type PreviewNode } from "@/lib/preview-graph";
import { fitPreview, layoutPreview } from "@/lib/preview-layout";
import { relationshipTypeName } from "@/lib/type-names";

export type GraphSelection = { kind: "node"; node: PreviewNode } | { kind: "edge"; edge: PreviewEdge } | null;

export function PreviewGraphCanvas({
  graph,
  showNames,
  onSelect,
}: {
  graph: PreviewGraph;
  /** Draw every edge's relationship name; off, only the selected ones (#143). */
  showNames: boolean;
  onSelect: (selection: GraphSelection) => void;
}) {
  const container = useRef<HTMLDivElement>(null);
  const onSelectRef = useRef(onSelect);
  useEffect(() => {
    onSelectRef.current = onSelect;
  }, [onSelect]);
  const showNamesRef = useRef(showNames);
  const graphRef = useRef<cytoscape.Core | null>(null);

  useEffect(() => {
    const element = container.current;
    if (!element) return;
    const style = (color: (name: string) => string): cytoscape.StylesheetJsonBlock[] => [
      ...graphStyle(color),
      {
        selector: "node.stub",
        style: {
          "background-color": color("--surface"),
          "border-style": "dotted",
          "border-color": color("--ink-faint"),
          color: color("--ink-faint"),
        },
      },
      // Clicking an edge still names it there.
      { selector: "edge:selected", style: { "min-zoomed-font-size": 0 } },
      {
        selector: ":selected",
        style: { "overlay-color": color("--accent"), "overlay-opacity": 0.15, "overlay-padding": 6 },
      },
    ];

    const nodesById = new Map(graph.nodes.map((n) => [n.id, n]));
    const edgesById = new Map(graph.edges.map((e) => [e.id, e]));

    const cy = cytoscape({
      container: element,
      boxSelectionEnabled: false,
      elements: [
        ...graph.nodes.map((n) => ({
          group: "nodes" as const,
          data: { id: n.id, label: n.label },
          classes: n.stub ? "stub" : "",
        })),
        ...graph.edges.map((e) => {
          const style = edgeStyle(e.relationship);
          return {
            group: "edges" as const,
            data: { id: e.id, source: e.source, target: e.target, label: relationshipTypeName(e.relationship.type) },
            classes: `${style.line} ${style.color}`,
          };
        }),
      ],
      style: style(themeColors(element)),
      // Laid out below, once Cytoscape knows the canvas size.
      layout: { name: "preset" },
      maxZoom: 3,
    });

    graphRef.current = cy;
    syncEdgeNames(cy, showNamesRef.current);
    cy.on("select unselect", () => syncEdgeNames(cy, showNamesRef.current));

    let size = "";
    const draw = () => {
      cy.resize();
      const next = `${cy.width()}x${cy.height()}`;
      if (next === size) return;
      size = next;
      layoutPreview(cy, { width: cy.width(), height: cy.height() });
      fitPreview(cy);
    };
    draw();
    const observer = new ResizeObserver(draw);
    observer.observe(element);
    // Recolour in place when the device changes scheme (#140).
    const stopWatching = onColorSchemeChange(() => cy.style(style(themeColors(element))));

    cy.on("tap", "node", (event) => {
      const node = nodesById.get(event.target.id());
      if (node) onSelectRef.current({ kind: "node", node });
    });
    cy.on("tap", "edge", (event) => {
      const edge = edgesById.get(event.target.id());
      if (edge) onSelectRef.current({ kind: "edge", edge });
    });
    cy.on("tap", (event) => {
      if (event.target === cy) onSelectRef.current(null);
    });

    return () => {
      observer.disconnect();
      stopWatching();
      cy.destroy();
      graphRef.current = null;
    };
  }, [graph]);

  useEffect(() => {
    showNamesRef.current = showNames;
    if (graphRef.current) syncEdgeNames(graphRef.current, showNames);
  }, [showNames]);

  return <div ref={container} className="h-full w-full" data-testid="preview-graph" />;
}
