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
