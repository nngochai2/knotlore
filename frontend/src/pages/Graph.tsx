/** The Graph page (#13; spec §9, ADR-0017, ADR-0042): a loop for correcting
 * extraction errors, not a graph editor. Search for a node, see its
 * neighbourhood, expand it, and create, retype or delete relationships.
 * Nodes are never created or edited.
 *
 * The canvas fills the page under the nav, with everything else over it. */
import { useRef, useState } from "react";
import { useMutation } from "@tanstack/react-query";

import { createRelationship, deleteRelationship, getSubgraph, retypeRelationship } from "@/api/graph";
import { useConfirm } from "@/components/confirm-dialog";
import { GraphCanvas } from "@/components/graph-canvas";
import { EdgePanel, Legend, SearchCard, SelectionBar } from "@/components/graph-panels";
import { Button } from "@/components/ui/button";
import { toast } from "@/hooks/use-toast";
import {
  graphErrorMessage,
  mergeSubgraph,
  removeEdge,
  replaceEdge,
  selectNode,
  typeColors,
  upsertEdge,
  type GraphEdge,
  type GraphView,
  type RelationshipType,
} from "@/lib/graph-view";

export function Graph() {
  const confirm = useConfirm();
  const [view, setView] = useState<GraphView | null>(null);
  const [truncated, setTruncated] = useState(false);
  const [selectedNodes, setSelectedNodes] = useState<string[]>([]);
  const [selectedEdge, setSelectedEdge] = useState<string | null>(null);
  // Counts searches opened, so a canvas is laid out afresh for each and a
  // late expansion of an earlier one is dropped.
  const [canvasKey, setCanvasKey] = useState(0);
  const currentKey = useRef(0);

  const clearSelection = () => {
    setSelectedNodes([]);
    setSelectedEdge(null);
  };

  const failed = (title: string) => (error: unknown) =>
    toast({ variant: "destructive", title, description: graphErrorMessage(error) });

  const load = useMutation({ mutationFn: getSubgraph });
  function open(nodeId: string) {
    // A per-call callback runs only for the latest search.
    load.mutate(nodeId, {
      onSuccess: (subgraph) => {
        currentKey.current += 1;
        setCanvasKey(currentKey.current);
        setView({ nodes: subgraph.nodes, edges: subgraph.relationships });
        setTruncated(subgraph.truncated);
        clearSelection();
      },
    });
  }

  const expand = useMutation({
    mutationFn: ({ nodeId }: { nodeId: string; key: number }) => getSubgraph(nodeId),
    onSuccess: (subgraph, { key }) => {
      if (key !== currentKey.current) return;
      setView((current) => current && mergeSubgraph(current, subgraph));
      setTruncated((current) => current || subgraph.truncated);
    },
    onError: failed("Couldn't expand the node"),
  });

  const create = useMutation({
    mutationFn: ({ from, to, type }: { from: string; to: string; type: RelationshipType }) =>
      createRelationship(from, to, type),
    onSuccess: ({ relationship, created }) => {
      setView((current) => current && upsertEdge(current, relationship));
      setSelectedNodes([]);
      setSelectedEdge(relationship.id);
      if (!created) toast({ title: "That relationship already existed", description: "It's now marked curated." });
    },
    onError: failed("Couldn't create the relationship"),
  });

  const retype = useMutation({
    mutationFn: ({ edge, type }: { edge: GraphEdge; type: RelationshipType }) => retypeRelationship(edge.id, type),
    onSuccess: (relationship, { edge }) => {
      setView((current) => current && replaceEdge(current, edge.id, relationship));
      setSelectedEdge((current) => (current === edge.id ? relationship.id : current));
    },
    onError: failed("Couldn't retype the relationship"),
  });

  const remove = useMutation({
    mutationFn: (edge: GraphEdge) => deleteRelationship(edge.id),
    onSuccess: (_, edge) => {
      setView((current) => current && removeEdge(current, edge.id));
      setSelectedEdge((current) => (current === edge.id ? null : current));
    },
    onError: failed("Couldn't delete the relationship"),
  });

  const nodesById = new Map(view?.nodes.map((n) => [n.id, n]));
  const nameOf = (id: string) => nodesById.get(id)?.name ?? id;
  const edge = view?.edges.find((e) => e.id === selectedEdge);
  const busy = create.isPending || retype.isPending || remove.isPending;

  async function confirmDelete(target: GraphEdge) {
    const confirmed = await confirm({
      title: "Delete this relationship?",
      description: `${nameOf(target.from_id)} ${target.type} ${nameOf(target.to_id)}. Re-ingestion won't bring it back.`,
      confirmLabel: "Delete",
    });
    if (confirmed) remove.mutate(target);
  }

  return (
    <div className="fixed inset-x-0 top-[57px] bottom-0 bg-[var(--bg)]">
      {view && (
        <GraphCanvas
          key={canvasKey}
          view={view}
          selectedNodes={selectedNodes}
          selectedEdge={selectedEdge}
          onTapNode={(id, additive) => {
            setSelectedEdge(null);
            setSelectedNodes((current) => selectNode(current, id, additive));
          }}
          onTapEdge={(id) => {
            setSelectedNodes([]);
            setSelectedEdge(id);
          }}
          onTapBackground={clearSelection}
        />
      )}

      <SearchCard onPick={(node) => open(node.id)} />

      {load.isError ? (
        <div role="alert" className="pointer-events-none absolute inset-0 flex items-center justify-center">
          <div className="pointer-events-auto rounded-lg border border-[var(--fail)] bg-[var(--surface)] p-4 text-sm">
            <p>{graphErrorMessage(load.error)}</p>
            <Button size="sm" variant="outline" className="mt-2.5" onClick={() => open(load.variables)}>
              Retry
            </Button>
          </div>
        </div>
      ) : (
        !view && (
          <p className="pointer-events-none absolute inset-0 flex items-center justify-center text-sm text-[var(--ink-muted)]">
            {load.isPending ? "Loading…" : "Search for a node to see what it's connected to."}
          </p>
        )
      )}

      {truncated && (
        <p className="absolute top-3 left-1/2 z-10 -translate-x-1/2 rounded-md bg-[var(--warn-soft)] px-3 py-1.5 text-xs text-[var(--warn)]">
          Too many neighbours to draw them all: showing only some.
        </p>
      )}

      {view && <Legend colors={typeColors(view.nodes)} />}

      <SelectionBar
        key={selectedNodes.join()}
        nodes={selectedNodes.flatMap((id) => nodesById.get(id) ?? [])}
        busy={busy || expand.isPending}
        onExpand={(node) => expand.mutate({ nodeId: node.id, key: canvasKey })}
        onCreate={(from, to, type) => create.mutate({ from: from.id, to: to.id, type })}
      />

      {edge && (
        <EdgePanel
          key={edge.id}
          edge={edge}
          from={nameOf(edge.from_id)}
          to={nameOf(edge.to_id)}
          busy={busy}
          onRetype={(type) => retype.mutate({ edge, type })}
          onDelete={() => confirmDelete(edge)}
          onClose={() => setSelectedEdge(null)}
        />
      )}
    </div>
  );
}
