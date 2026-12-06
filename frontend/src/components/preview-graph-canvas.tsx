/** The Rules page's read-only preview graph (#11), drawn with Cytoscape.js
 * (ADR-0042). Edges follow ADR-0017; stub nodes, endpoints the sample
 * didn't produce, are muted with a dotted outline. Clicking a node or edge
 * selects it; clicking the background clears the selection. */
import { useEffect, useRef } from "react";
import cytoscape from "cytoscape";

import { edgeStyle, type PreviewEdge, type PreviewGraph, type PreviewNode } from "@/lib/preview-graph";

export type GraphSelection = { kind: "node"; node: PreviewNode } | { kind: "edge"; edge: PreviewEdge } | null;

export function PreviewGraphCanvas({
  graph,
  onSelect,
}: {
  graph: PreviewGraph;
  onSelect: (selection: GraphSelection) => void;
}) {
  const container = useRef<HTMLDivElement>(null);
  const onSelectRef = useRef(onSelect);
  useEffect(() => {
    onSelectRef.current = onSelect;
  }, [onSelect]);

  useEffect(() => {
    const element = container.current;
    if (!element) return;
    // Cytoscape can't read CSS variables, so resolve the theme's colours.
    const css = getComputedStyle(element);
    const color = (name: string) => css.getPropertyValue(name).trim();
    const edgeColor = { gray: color("--ink-faint"), blue: color("--accent"), red: color("--fail") };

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
            data: { id: e.id, source: e.source, target: e.target, label: e.relationship.type },
            classes: `${style.line} ${style.color}`,
          };
        }),
      ],
      style: [
        {
          selector: "node",
          style: {
            label: "data(label)",
            "font-size": 11,
            color: color("--ink"),
            "text-valign": "bottom",
            "text-margin-y": 4,
            "text-wrap": "ellipsis",
            "text-max-width": "140px",
            width: 22,
            height: 22,
            "background-color": color("--accent-soft"),
            "border-width": 2,
            "border-color": color("--accent"),
          },
        },
        {
          selector: "node.stub",
          style: {
            "background-color": color("--surface"),
            "border-style": "dotted",
            "border-color": color("--ink-faint"),
            color: color("--ink-faint"),
          },
        },
        {
          selector: "edge",
          style: {
            width: 1.5,
            "curve-style": "bezier",
            "target-arrow-shape": "triangle",
            label: "data(label)",
            "font-size": 9,
            color: color("--ink-muted"),
            "text-rotation": "autorotate",
            "text-background-color": color("--surface"),
            "text-background-opacity": 1,
          },
        },
        { selector: "edge.dashed", style: { "line-style": "dashed" } },
        ...(["gray", "blue", "red"] as const).map((name) => ({
          selector: `edge.${name}`,
          style: { "line-color": edgeColor[name], "target-arrow-color": edgeColor[name] },
        })),
        {
          selector: ":selected",
          style: { "overlay-color": color("--accent"), "overlay-opacity": 0.15, "overlay-padding": 6 },
        },
      ],
      layout: { name: graph.nodes.length > 2 ? "cose" : "grid", animate: false, padding: 40 },
      // Fitting a two- or three-node graph would otherwise zoom it right in.
      maxZoom: 1.3,
    });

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

    return () => cy.destroy();
  }, [graph]);

  return <div ref={container} className="h-full w-full" data-testid="preview-graph" />;
}
