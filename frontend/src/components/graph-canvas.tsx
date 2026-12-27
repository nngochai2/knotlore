/** The Graph page's Cytoscape canvas (#13). It applies each change to the
 * view in place, so nodes already drawn stay put; a new search remounts it
 * (by `key`) for a fresh layout. Selection is the page's, shown as a class. */
import { useEffect, useRef } from "react";
import cytoscape from "cytoscape";

import { drawView, needsRefit, PHONE_WIDTH, rememberLayout, type Layout } from "@/lib/graph-draw";
import { graphStyle, onColorSchemeChange, syncEdgeNames, themeColors } from "@/lib/graph-style";
import { bringIntoView, fitInside, sameViewport, type GraphView, type Viewport } from "@/lib/graph-view";
import { layoutPreview } from "@/lib/preview-layout";

/** Room for the search card and selection bar, above and below, and the
 * legend on the left. */
const OVERLAYS = { top: 72, right: 40, bottom: 72, left: 170 };
/** The same, with the edge panel (320px wide, 12px in from the right) open. */
const BESIDE_PANEL = { ...OVERLAYS, right: 344 };

// On phones use the width above the legend instead of taking a
// desktop-sized margin out of an already narrow workspace.
function overlays(cy: cytoscape.Core) {
  if (cy.width() >= PHONE_WIDTH) return OVERLAYS;
  return { top: Math.min(112, cy.height() * 0.25), right: 20, bottom: Math.min(300, cy.height() * 0.42), left: 20 };
}

function fit(cy: cytoscape.Core) {
  const size = { width: cy.width(), height: cy.height() };
  cy.viewport(fitInside(cy.elements().boundingBox(), size, overlays(cy), 1.5));
}

export function GraphCanvas({
  layoutKey,
  layout,
  view,
  selectedNodes,
  selectedEdge,
  showNames,
  onTapNode,
  onTapEdge,
  onTapBackground,
}: {
  /** Which view this canvas draws; fixed for the canvas's life. */
  layoutKey: number;
  /** Kept by the page: the canvas restores it, and fills it on unmount. */
  layout: { current: Layout | null };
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

    let size = { width: element.clientWidth, height: element.clientHeight };
    const resize = new ResizeObserver(() => {
      const next = { width: element.clientWidth, height: element.clientHeight };
      if (next.width === size.width && next.height === size.height) return;
      const previous = size;
      size = next;
      cy.resize();
      if (needsRefit(cy, previous, next)) fit(cy);
    });
    resize.observe(element);

    cy.on("tap", "node", (event) => {
      const { ctrlKey, metaKey, shiftKey } = event.originalEvent as MouseEvent;
      handlers.current.onTapNode(event.target.id(), ctrlKey || metaKey || shiftKey);
    });
    cy.on("tap", "edge", (event) => handlers.current.onTapEdge(event.target.id()));
    cy.on("tap", (event) => {
      if (event.target === cy) handlers.current.onTapBackground();
    });

    return () => {
      resize.disconnect();
      stopWatching();
      if (cy.nodes().nonempty()) layout.current = rememberLayout(cy, layoutKey);
      cy.destroy();
      graph.current = null;
    };
  }, [layout, layoutKey]);

  useEffect(() => {
    const cy = graph.current;
    if (!cy) return;
    const remembered = layout.current?.key === layoutKey ? layout.current : null;
    const next = drawView(cy, view, remembered);
    if (next === "layout") {
      const { top, right, bottom, left } = overlays(cy);
      layoutPreview(cy, {
        width: cy.width() - left - right,
        height: cy.height() - top - bottom,
      });
    }
    if (next) fit(cy);
  }, [view, layout, layoutKey]);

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
    // On small screens the edge panel sits below the graph.
    const insets = size.width < PHONE_WIDTH
      ? { ...overlays(cy), bottom: size.height * 0.5 }
      : BESIDE_PANEL;
    const next = bringIntoView(ends.renderedBoundingBox(), current, size, insets);
    if (!next) return;
    moved.current = { from: moved.current?.from ?? current, to: next };
    cy.viewport(next);
  }, [selectedEdge, selectedNodes]);

  return <div ref={container} className="h-full w-full" data-testid="graph-canvas" />;
}
