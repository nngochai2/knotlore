/** The Landing page's shortcut cards (#21; ADR-0023 as amended): one per
 * v0.1 source, worded as what the graph gets from it, the traceability
 * source first (ADR-0027, ADR-0034). Each links into Ingest with the source
 * and sink pre-filled; the graph is the only sink until the vector sink
 * ships, so the cards don't name it. */

export interface LandingCard {
  sourceType: string;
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

/** "Or start from a blank form": Ingest with nothing pre-filled. */
export const BLANK_INGEST_HREF = "/ingest";

/** The graph, the one sink until the vector sink ships after v0.1. */
const GRAPH_SINKS = ["neo4j"];

const card = (sourceType: string, title: string, description: string): LandingCard => ({
  sourceType,
  sinks: GRAPH_SINKS,
  title,
  description,
});

export const LANDING_CARDS: LandingCard[] = [
  card(
    "azure_devops",
    "Azure DevOps project",
    "Work items, the changesets that implement them and the files those changed: which requirements a file touches, and why it changed.",
  ),
  card(
    "docx",
    "Spec documents",
    "Word specs with requirement tables: each requirement, where it's specified and what it relates to.",
  ),
  card(
    "obsidian",
    "Obsidian vault",
    "Notes and the wikilinks between them: the design decisions and context your team wrote down.",
  ),
];
