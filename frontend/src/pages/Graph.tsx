/** The Graph page (#13, #142; spec §9, ADR-0017, ADR-0042): a loop for
 * correcting extraction errors, not a graph editor. It opens on the overview,
 * the most-connected nodes up to a server cap; search jumps to a node's
 * neighbourhood, and "Show overview" returns. Expand a node, and create,
 * retype or delete relationships. Nodes are never created or edited.
 *
 * The canvas fills the page under the nav, with everything else over it.
 * The view, selection, search and toggles are page state (#141, ADR-0045):
 * moving to another tab and back restores them, and a reload starts over. */
import { useEffect, useRef } from "react";
import { useMutation } from "@tanstack/react-query";

import { createRelationship, deleteRelationship, getOverview, getSubgraph, retypeRelationship } from "@/api/graph";
import { useConfirm } from "@/components/confirm-dialog";
import { GraphCanvas } from "@/components/graph-canvas";
import { EdgePanel, Legend, SearchCard, SelectionBar } from "@/components/graph-panels";
import { Button } from "@/components/ui/button";
import { usePageState } from "@/hooks/use-page-state";
import { toast } from "@/hooks/use-toast";
import { createGraphLoader } from "@/lib/graph-load";
import { pageState } from "@/lib/page-state";
import {
  edgeSentence,
  graphErrorMessage,
  mergeSubgraph,
  overviewNotice,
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
  const [view, setView] = usePageState<GraphView | null>("graph.view", null);
  const [truncated, setTruncated] = usePageState("graph.truncated", false);
  const [showNames, setShowNames] = usePageState("graph.showNames", true);
  // Set while the view is the overview: how many of the graph's nodes it drew.
  const [overview, setOverview] = usePageState<{ shown: number; total: number } | null>("graph.overview", null);
  const [selectedNodes, setSelectedNodes] = usePageState<string[]>("graph.selectedNodes", []);
  const [selectedEdge, setSelectedEdge] = usePageState<string | null>("graph.selectedEdge", null);
  // Counts views opened, so a canvas is laid out afresh for each and a late
  // expansion of an earlier one is dropped. Read from the store, not from a
  // render, so an answer that lands while the page is away compares against
  // the view it will come back to.
  const [canvasKey, setCanvasKey] = usePageState("graph.canvasKey", 0);
  const currentKey = () => pageState.get<number>("graph.canvasKey");

  const clearSelection = () => {
    setSelectedNodes([]);
    setSelectedEdge(null);
  };

  const failed = (title: string) => (error: unknown) =>
    toast({ variant: "destructive", title, description: graphErrorMessage(error) });

  // Kept with the page state, so a load still running when the user left
  // is dropped if they open another view after coming back (its setters
  // write to the store, whichever visit made them).
  const [loader] = usePageState("graph.loader", () =>
    createGraphLoader({
      fetchOverview: getOverview,
      fetchSubgraph: getSubgraph,
      onLoaded: (loaded) => {
        setCanvasKey((key) => key + 1);
        setView({ nodes: loaded.nodes, edges: loaded.relationships });
        setTruncated(loaded.truncated);
        setOverview(loaded.total === null ? null : { shown: loaded.nodes.length, total: loaded.total });
        clearSelection();
      },
    }),
  );
  const load = useMutation(loader.options);
  const open = (nodeId: string | null) => load.mutate(loader.request(nodeId));
  // The page opens on the overview, unless the user is coming back to a view.
  const opened = useRef(view !== null);
  useEffect(() => {
    if (opened.current) return;
    opened.current = true;
    open(null);
  });

  const expand = useMutation({
    mutationFn: ({ nodeId }: { nodeId: string; key: number }) => getSubgraph(nodeId),
    onSuccess: (subgraph, { key }) => {
      if (key !== currentKey()) return;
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
      description: `${edgeSentence(nameOf(target.from_id), target, nameOf(target.to_id))}. Re-ingestion won't bring it back.`,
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
          showNames={showNames}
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
      {!overview && view && (
        <Button
          size="sm"
          variant="outline"
          className="absolute top-3 left-[21.5rem] z-20 bg-[var(--surface)]"
          disabled={load.isPending}
          onClick={() => open(null)}
        >
          Show overview
        </Button>
      )}

      {load.isError ? (
        <div role="alert" className="pointer-events-none absolute inset-0 flex items-center justify-center">
          <div className="pointer-events-auto rounded-lg border border-[var(--fail)] bg-[var(--surface)] p-4 text-sm">
            <p>{graphErrorMessage(load.error)}</p>
            <Button size="sm" variant="outline" className="mt-2.5" onClick={() => open(load.variables.nodeId)}>
              Retry
            </Button>
          </div>
        </div>
      ) : (
        !view && (
          <p className="pointer-events-none absolute inset-0 flex items-center justify-center text-sm text-[var(--ink-muted)]">
            Loading…
          </p>
        )
      )}

      {view && view.nodes.length === 0 && !load.isPending && (
        <p className="pointer-events-none absolute inset-0 flex items-center justify-center text-sm text-[var(--ink-muted)]">
          {overview ? "The graph is empty. Ingest a source to fill it." : "Nothing to draw here. Search for a node."}
        </p>
      )}

      {(overview ? overviewNotice(view?.nodes.length ?? 0, overview.shown, overview.total) : truncated) && (
        <p className="absolute top-3 left-1/2 z-10 -translate-x-1/2 rounded-md bg-[var(--warn-soft)] px-3 py-1.5 text-xs text-[var(--warn)]">
          {overview
            ? overviewNotice(view?.nodes.length ?? 0, overview.shown, overview.total)
            : "Too many neighbours to draw them all: showing only some."}
        </p>
      )}

      {view && view.nodes.length > 0 && <Legend colors={typeColors(view.nodes)} showNames={showNames} onShowNames={setShowNames} />}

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
