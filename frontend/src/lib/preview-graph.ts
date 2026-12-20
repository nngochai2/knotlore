/** A preview's extraction result as a graph (#11, ADR-0042): one node per
 * extracted entity, one edge per relationship. A relationship can point at
 * an entity this sample didn't produce (an Obsidian wikilink to another
 * note, say); that endpoint becomes a *stub* node, so the edge still has
 * somewhere to land. */
import type { Schemas } from "@/api/http";

export type PreviewResult = Schemas["ExtractionResultOut"];
export type PreviewEntity = PreviewResult["entities"][number];
export type PreviewRelationship = PreviewResult["relationships"][number];

export type PreviewNode = {
  id: string;
  label: string;
  /** The entity type; `null` for a stub. */
  type: string | null;
  stub: boolean;
  entity: PreviewEntity | null;
};

export type PreviewEdge = {
  id: string;
  source: string;
  target: string;
  relationship: PreviewRelationship;
};

export type PreviewGraph = { nodes: PreviewNode[]; edges: PreviewEdge[] };

/** What a relationship endpoint is called: its name, or its id when
 * nothing in the source named it. */
export function endpointName(id: string, name: string | null | undefined): string {
  return name || id;
}

export function toPreviewGraph(result: PreviewResult): PreviewGraph {
  const nodes: PreviewNode[] = result.entities.map((entity) => ({
    id: entity.id,
    label: entity.name,
    type: entity.type,
    stub: false,
    entity,
  }));
  const known = new Set(nodes.map((n) => n.id));

  const edges = result.relationships.map((relationship, index) => {
    for (const [endpoint, name] of [
      [relationship.from_id, relationship.from_name],
      [relationship.to_id, relationship.to_name],
    ] as const) {
      if (!known.has(endpoint)) {
        known.add(endpoint);
        const label = endpointName(endpoint, name);
        nodes.push({ id: endpoint, label, type: null, stub: true, entity: null });
      }
    }
    return {
      // The index keeps parallel edges of the same type apart.
      id: `${relationship.from_id}-${relationship.type}-${relationship.to_id}#${index}`,
      source: relationship.from_id,
      target: relationship.to_id,
      relationship,
    };
  });

  return { nodes, edges };
}

export type EdgeStyle = { line: "solid" | "dashed"; color: "gray" | "blue" | "red" };

/** ADR-0017: the orphaned warning overrides origin, so it's checked first;
 * then extracted is dashed gray, explicit solid gray, curated solid blue. */
export function edgeStyle(relationship: { origin: string; properties: Record<string, unknown> }): EdgeStyle {
  if (relationship.properties["orphaned"] === true) return { line: "solid", color: "red" };
  if (relationship.origin === "curated") return { line: "solid", color: "blue" };
  if (relationship.origin === "extracted") return { line: "dashed", color: "gray" };
  return { line: "solid", color: "gray" };
}
