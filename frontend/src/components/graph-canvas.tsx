/** The Graph page's Cytoscape canvas (#13). It applies each change to the
 * view in place, so nodes already drawn stay put; a new search remounts it
 * (by `key`) for a fresh layout. Selection is the page's, shown as a class. */
import { useEffect, useRef } from "react";
import cytoscape from "cytoscape";

import { graphStyle, onColorSchemeChange, syncEdgeNames, themeColors } from "@/lib/graph-style";
import {
  bringIntoView,
  fitInside,
  placeNewNodes,
  sameViewport,
  typeColors,
  type GraphView,
  type Viewport,
} from "@/lib/graph-view";
import { edgeStyle } from "@/lib/preview-graph";
import { layoutPreview } from "@/lib/preview-layout";

/** Room for the search card and selection bar, above and below, and the
 * legend on the left. */
const OVERLAYS = { top: 72, right: 40, bottom: 72, left: 170 };
/** The same, with the edge panel (320px wide, 12px in from the right) open. */
const BESIDE_PANEL = { ...OVERLAYS, right: 344 };

function fit(cy: cytoscape.Core) {
  const size = { width: cy.width(), height: cy.height() };
  cy.viewport(fitInside(cy.elements().boundingBox(), size, OVERLAYS, 1.5));
}

export function GraphCanvas({
  view,
  selectedNodes,
  selectedEdge,
  showNames,
  onTapNode,
  onTapEdge,
  onTapBackground,
}: {
  view: GraphView;
  selectedNodes: string[];
  selectedEdge: string | null;
  /** Draw every edge's relationship name; off, only the chosen ones (#143). */
  showNames: boolean;
  /** `additive` is a Ctrl/Cmd (or Shift) click. */
  onTapNode: (id: string, additive: boolean) => void;
  onTapEdge: (id: string) => void;
  onTapBackground: () => void;
}) {
  const container = useRef<HTMLDivElement>(null);
  const graph = useRef<cytoscape.Core | null>(null);
  const handlers = useRef({ onTapNode, onTapEdge, onTapBackground });
  useEffect(() => {
    handlers.current = { onTapNode, onTapEdge, onTapBackground };
  });

  useEffect(() => {
    const element = container.current;
    if (!element) return;
    const style = (color: (name: string) => string): cytoscape.StylesheetJsonBlock[] => [
      ...graphStyle(color),
      { selector: "node[color]", style: { "background-color": "data(color)", "border-color": "data(color)" } },
      {
        selector: ".chosen",
        style: {
          "overlay-color": color("--accent"),
          "overlay-opacity": 0.25,
          "overlay-padding": 6,
          "min-zoomed-font-size": 0,
        },
      },
    ];
    const cy = cytoscape({
      container: element,
      boxSelectionEnabled: false,
      autounselectify: true,
      maxZoom: 3,
      style: style(themeColors(element)),
    });
    // Recolour in place when the device changes scheme (#140).
    const stopWatching = onColorSchemeChange(() => cy.style(style(themeColors(element))));
    graph.current = cy;

    cy.on("tap", "node", (event) => {
      const { ctrlKey, metaKey, shiftKey } = event.originalEvent as MouseEvent;
      handlers.current.onTapNode(event.target.id(), ctrlKey || metaKey || shiftKey);
    });
    cy.on("tap", "edge", (event) => handlers.current.onTapEdge(event.target.id()));
    cy.on("tap", (event) => {
      if (event.target === cy) handlers.current.onTapBackground();
    });

    return () => {
      stopWatching();
      cy.destroy();
      graph.current = null;
    };
  }, []);

  useEffect(() => {
    const cy = graph.current;
    if (!cy) return;
    const colors = typeColors(view.nodes);
    const wanted = new Set([...view.nodes, ...view.edges].map((item) => item.id));
    cy.elements()
      .filter((element) => !wanted.has(element.id()))
      .remove();

    const first = cy.nodes().empty();
    const drawn = new Map(cy.nodes().map((n) => [n.id(), { ...n.position() }]));
    const fresh = view.nodes.filter((n) => !drawn.has(n.id));
    const placed = first ? undefined : placeNewNodes(drawn, fresh.map((n) => n.id), view.edges);

    cy.batch(() => {
      for (const node of view.nodes) {
        const color = node.type === null ? undefined : colors.get(node.type);
        const data = { id: node.id, label: node.name, ...(color && { color }) };
        if (drawn.has(node.id)) cy.getElementById(node.id).data(data);
        else cy.add({ group: "nodes", data, position: placed?.get(node.id) });
      }
      for (const edge of view.edges) {
        const { line, color } = edgeStyle(edge);
        const data = { id: edge.id, source: edge.from_id, target: edge.to_id, label: edge.type };
        const existing = cy.getElementById(edge.id);
        const element = existing.empty() ? cy.add({ group: "edges", data }) : existing;
        element.classes(`${line} ${color}`);
      }
    });

    if (first) {
      layoutPreview(cy, {
        width: cy.width() - OVERLAYS.left - OVERLAYS.right,
        height: cy.height() - OVERLAYS.top - OVERLAYS.bottom,
      });
    }
    if (fresh.length > 0) fit(cy);
  }, [view]);

  useEffect(() => {
    const cy = graph.current;
    if (!cy) return;
    cy.elements().removeClass("chosen");
    for (const id of [...selectedNodes, ...(selectedEdge ? [selectedEdge] : [])]) {
      cy.getElementById(id).addClass("chosen");
    }
    syncEdgeNames(cy, showNames);
  }, [view, selectedNodes, selectedEdge, showNames]);

  // The edge panel opens over the canvas, so move the view if it would cover
  // either end of the edge (#118). Closing it puts the view back, unless the
  // user has moved it since, or closed it by clicking a node: that node
  // mustn't jump away from the pointer.
  const moved = useRef<{ from: Viewport; to: Viewport } | null>(null);
  useEffect(() => {
    const cy = graph.current;
    if (!cy) return;
    const current = { zoom: cy.zoom(), pan: { ...cy.pan() } };
    if (moved.current && !sameViewport(current, moved.current.to)) moved.current = null;

    if (selectedEdge === null) {
      if (moved.current && selectedNodes.length === 0) cy.viewport(moved.current.from);
      moved.current = null;
      return;
    }
    const ends = cy.getElementById(selectedEdge).connectedNodes();
    if (ends.empty()) return;
    const size = { width: cy.width(), height: cy.height() };
    const next = bringIntoView(ends.renderedBoundingBox(), current, size, BESIDE_PANEL);
    if (!next) return;
    moved.current = { from: moved.current?.from ?? current, to: next };
    cy.viewport(next);
  }, [selectedEdge, selectedNodes]);

  return <div ref={container} className="h-full w-full" data-testid="graph-canvas" />;
}
