/** The Graph page (#13, #142; spec §9, ADR-0017, ADR-0042): a loop for
 * correcting extraction errors, not a graph editor. It opens on the overview,
 * the most-connected nodes up to a server cap; search jumps to a node's
 * neighbourhood, and "Show overview" returns. Expand a node, and create,
 * retype or delete relationships. Nodes are never created or edited.
 *
 * The canvas fills the page under the nav, with everything else over it.
 * The view, selection, search, toggles and layout are page state (#141,
 * ADR-0045): moving to another tab and back restores them, and a reload starts
 * over. On the way back the view's data is read again (#164). */
import { useEffect, useRef } from "react";
import { useMutation } from "@tanstack/react-query";

import {
  createRelationship,
  deleteRelationship,
  getDocumentGraph,
  getOverview,
  getSubgraph,
  retypeRelationship,
} from "@/api/graph";
import { useConfirm } from "@/components/confirm-dialog";
import { GraphCanvas } from "@/components/graph-canvas";
import { EdgePanel, Legend, SearchCard, SelectionBar } from "@/components/graph-panels";
import { Button } from "@/components/ui/button";
import { usePageRef, usePageState } from "@/hooks/use-page-state";
import { toast } from "@/hooks/use-toast";
import type { Layout } from "@/lib/graph-draw";
import { createGraphLoader, type ViewCenter } from "@/lib/graph-load";
import { refreshView, reselect } from "@/lib/graph-refresh";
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

export function Graph({ jump }: { jump?: { key: string; center: ViewCenter } }) {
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
  // What the view was made from, so it can be read again (#164).
  const [center, setCenter] = usePageState<ViewCenter | null>("graph.center", null);
  const [expanded, setExpanded] = usePageState<string[]>("graph.expanded", []);
  const layout = usePageRef<Layout | null>("graph.layout", null);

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
      fetchDocument: getDocumentGraph,
      onLoaded: (loaded) => {
        setCanvasKey((key) => key + 1);
        setCenter(loaded.center);
        setExpanded([]);
        setView({ nodes: loaded.nodes, edges: loaded.relationships });
        setTruncated(loaded.truncated);
        setOverview(loaded.total === null ? null : { shown: loaded.nodes.length, total: loaded.total });
        clearSelection();
      },
    }),
  );
  const load = useMutation(loader.options);
  const open = (target: ViewCenter | null) => load.mutate(loader.request(target));
  // Coming back to a view reads its data again. The answer is dropped if
  // another view was opened meanwhile, and asked for again if the user changed
  // this one: it may predate the change.
  const refresh = useMutation({
    mutationFn: async (started: { view: GraphView; key: number }) =>
      refreshView(
        started.view,
        { center: pageState.get("graph.center")!, expanded: pageState.get("graph.expanded")! },
        { fetchOverview: getOverview, fetchSubgraph: getSubgraph, fetchDocument: getDocumentGraph },
      ),
    onSuccess: (refreshed, started) => {
      if (started.key !== currentKey()) return;
      const current = pageState.get<GraphView>("graph.view")!;
      if (current !== started.view) {
        refresh.mutate({ view: current, key: started.key });
        return;
      }
      if (!refreshed) {
        open(null);
        return;
      }
      setView(refreshed.view);
      setTruncated(refreshed.truncated);
      setOverview(refreshed.overview);
      setExpanded(refreshed.expanded);
      const selection = reselect(
        { nodes: pageState.get("graph.selectedNodes")!, edge: pageState.get("graph.selectedEdge")! },
        started.view,
        refreshed.view,
      );
      // The same array if nothing went, so the selection bar keeps its place.
      setSelectedNodes((nodes) => (selection.nodes.length === nodes.length ? nodes : selection.nodes));
      setSelectedEdge(selection.edge);
    },
    onError: failed("Couldn't refresh the view"),
  });

  // A search command takes precedence over restoring or opening the overview.
  const opened = useRef<string | null>(null);
  useEffect(() => {
    if (jump && opened.current !== jump.key) {
      opened.current = jump.key;
      open(jump.center);
      return;
    }
    if (opened.current !== null) return;
    opened.current = "initial";
    if (view) refresh.mutate({ view, key: canvasKey });
    else open(null);
  });

  const expand = useMutation({
    mutationFn: ({ nodeId }: { nodeId: string; key: number }) => getSubgraph(nodeId),
    onSuccess: (subgraph, { nodeId, key }) => {
      if (key !== currentKey()) return;
      setExpanded((ids) => (ids.includes(nodeId) ? ids : [...ids, nodeId]));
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
    <div className="relative h-[var(--workspace-height)] overflow-hidden bg-[var(--canvas)]">
      {view && (
        <GraphCanvas
          key={canvasKey}
          layoutKey={canvasKey}
          layout={layout}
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
          className="absolute top-[4.75rem] left-3 z-10 bg-[var(--surface)] sm:top-3 sm:left-[21.5rem]"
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
            <Button size="sm" variant="outline" className="mt-2.5" onClick={() => open(load.variables.center)}>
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
          {overview ? "The graph is empty. Add a source to fill it." : "Nothing to draw here. Search for a node."}
        </p>
      )}

      {(overview ? overviewNotice(view?.nodes.length ?? 0, overview.shown, overview.total) : truncated) && (
        <p className="absolute top-3 left-1/2 z-10 -translate-x-1/2 rounded-md bg-[var(--warn-soft)] px-3 py-1.5 text-xs text-[var(--warn)]">
          {overview
            ? overviewNotice(view?.nodes.length ?? 0, overview.shown, overview.total)
            : center && typeof center !== "string" && expanded.length === 0
              ? "Too much to draw it all: showing only some of this document."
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
