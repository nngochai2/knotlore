/** The Landing page's shortcut cards (#21; ADR-0023 as amended): one per
 * v0.1 source, worded as what the graph gets from it, the traceability
 * source first (ADR-0027, ADR-0034). Each links into Ingest with the source
 * and sink pre-filled; the graph is the only sink until the vector sink
 * ships, so the cards don't name it. */

import type { GraphNode } from "@/lib/graph-view";
import { displaySourcePath } from "@/lib/registry";

export interface LandingCard {
  sourceType: "azure_devops" | "docx" | "obsidian";
  sinks: string[];
  title: string;
  description: string;
}

/** Ingest reads `source_type` and comma-separated `sinks` from its URL and
 * starts on "New instance" with the name blank (ADR-0025, ADR-0026). */
export function ingestHref(sourceType: string, sinks: string[]): string {
  return `/ingest?source_type=${encodeURIComponent(sourceType)}&sinks=${sinks.map(encodeURIComponent).join(",")}`;
}

/** Where a card links: Ingest with its source and sinks pre-filled. */
export function cardHref(card: LandingCard): string {
  return ingestHref(card.sourceType, card.sinks);
}

/** The header and the empty graph shortcut open the wizard without prefill. */
export const BLANK_INGEST_HREF = "/ingest";

/** The graph, the one sink until the vector sink ships after v0.1. */
const GRAPH_SINKS = ["neo4j"];

export const LANDING_CARDS: LandingCard[] = [
  {
    sourceType: "azure_devops",
    sinks: GRAPH_SINKS,
    title: "Azure DevOps",
    description: "Trace work items and changesets to the files they touched.",
  },
  {
    sourceType: "docx",
    sinks: GRAPH_SINKS,
    title: "Word documents",
    description: "Extract requirements and relationships from your .docx specs.",
  },
  {
    sourceType: "obsidian",
    sinks: GRAPH_SINKS,
    title: "Obsidian vault",
    description: "Turn notes, tags, and links into a connected graph.",
  },
];

/** A fixture alone doesn't identify the bundled project. Mixed and unknown
 * workspaces use the ordinary graph action. */
export function homeAction(total: number | undefined, sampleRoot: string | null | undefined, paths: string[]) {
  if (total === 0) return { title: "Add source", to: BLANK_INGEST_HREF };
  const sample =
    total !== undefined && !!sampleRoot && paths.length > 0 &&
    paths.every((path) => displaySourcePath(path).path.startsWith(sampleRoot + "/"));
  return { title: sample ? "Explore sample" : "Explore graph", to: "/graph" };
}

export type Highlight = { id: string; label: string; type: string | null };

/** Prefer one of each traceability type, then fill remaining slots with
 * other named nodes. Overview order isn't guaranteed. Only req_id is read
 * from properties. Never use a raw node ID or a full file path as copy. */
export function highlights(nodes: Pick<GraphNode, "id" | "name" | "type" | "properties">[]): Highlight[] {
  const choices: Highlight[] = [];
  for (const { id, type, name, properties } of nodes) {
    let label = name.trim();
    if (type === "REQUIREMENT" && typeof properties.req_id === "string") label = properties.req_id.trim();
    if (type === "SOURCE_FILE") label = label.split(/[\\/]/).pop() ?? "";
    if (!id || !label || label === id || /[\\/]/.test(label)) continue;
    choices.push({ id, type, label });
  }
  choices.sort((a, b) => a.label.localeCompare(b.label) || a.id.localeCompare(b.id));
  const result: Highlight[] = [];
  for (const type of ["REQUIREMENT", "COMMIT", "SOURCE_FILE"]) {
    const match = choices.find((item) => item.type === type && !result.some((other) => other.label === item.label));
    if (match) result.push(match);
  }
  for (const item of choices) {
    if (result.length === 3) break;
    if (!result.some((other) => other.label === item.label)) result.push(item);
  }
  return result;
}
