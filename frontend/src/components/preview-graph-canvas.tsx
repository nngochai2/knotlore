/** The Rules page's read-only preview graph (#11), drawn with Cytoscape.js
 * (ADR-0042). Edges follow ADR-0017; stub nodes, endpoints the sample
 * didn't produce, are muted with a dotted outline. Clicking a node or edge
 * selects it; clicking the background clears the selection. It's laid out
 * to fill its box, and again whenever that box changes size (#79). */
import { useEffect, useRef } from "react";
import cytoscape from "cytoscape";

import { edgeStyle, type PreviewEdge, type PreviewGraph, type PreviewNode } from "@/lib/preview-graph";
import { fitPreview, layoutPreview } from "@/lib/preview-layout";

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
            "font-size": 12,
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
            "font-size": 10,
            color: color("--ink-muted"),
            "text-rotation": "autorotate",
            "text-background-color": color("--surface"),
            "text-background-opacity": 1,
            // In a canvas too narrow to read them, leave them out (#79).
            "min-zoomed-font-size": 7,
          },
        },
        // Clicking an edge still names it there.
        { selector: "edge:selected", style: { "min-zoomed-font-size": 0 } },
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
      // Laid out below, once Cytoscape knows the canvas size.
      layout: { name: "preset" },
      maxZoom: 3,
    });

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
      cy.destroy();
    };
  }, [graph]);

  return <div ref={container} className="h-full w-full" data-testid="preview-graph" />;
}
