/** Where the Rules page's preview graph puts its nodes and how far it zooms
 * (#79). The same preview at the same canvas size always draws the same
 * picture, so it can be redrawn whenever the canvas changes size. */
import type cytoscape from "cytoscape";

export type CanvasSize = { width: number; height: number };

/** The share of the canvas the node centres are laid out in; labels stick
 * out past it. */
const SPREAD = 0.85;
const FIT_PADDING = 32;
/** Height over width: stretched any taller, edges run near vertical and their
 * labels hit the node labels. */
const MAX_ASPECT = 1.2;
/** A one- or three-node preview would otherwise be blown up to fill. */
const MAX_FIT_ZOOM = 1.5;

/** The force layout runs on the main thread, and its cost grows with the node
 * count squared; past this many nodes it gets fewer passes so a capped
 * overview (#142) opens without freezing the page. */
const FULL_LAYOUT_NODES = 100;
const FULL_LAYOUT_ITERATIONS = 1000;
const MIN_LARGE_ITERATIONS = 60;

/** Force-layout passes for `count` nodes: all of them for a small graph, then
 * fewer in proportion to the growth of the work. */
export function layoutIterations(count: number): number {
  if (count <= FULL_LAYOUT_NODES) return FULL_LAYOUT_ITERATIONS;
  const share = (FULL_LAYOUT_NODES / count) ** 2;
  return Math.max(MIN_LARGE_ITERATIONS, Math.round(FULL_LAYOUT_ITERATIONS * share));
}

export function layoutPreview(cy: cytoscape.Core, { width, height }: CanvasSize): void {
  const boundingBox = { x1: 0, y1: 0, w: width * SPREAD, h: Math.min(height, width * MAX_ASPECT) * SPREAD };
  if (cy.nodes().length <= 2) {
    cy.layout({ name: "grid", rows: 1, boundingBox }).run();
    return;
  }
  // The force layout starts from where the nodes are: a circle, not wherever
  // the last run (or chance) left them.
  cy.layout({ name: "circle", boundingBox }).run();
  cy.layout({
    name: "cose",
    animate: false,
    randomize: false,
    numIter: layoutIterations(cy.nodes().length),
    boundingBox,
    // Long, stiff edges leave room for the relationship type between nodes.
    nodeDimensionsIncludeLabels: true,
    idealEdgeLength: () => 140,
    edgeElasticity: () => 100,
    nodeRepulsion: () => 100_000,
    gravity: 0.25,
  }).run();
}

/** Fills the canvas with the laid-out graph, up to the zoom cap. */
export function fitPreview(cy: cytoscape.Core): void {
  cy.fit(undefined, FIT_PADDING);
  if (cy.zoom() > MAX_FIT_ZOOM) {
    cy.zoom(MAX_FIT_ZOOM);
    cy.center();
  }
}
