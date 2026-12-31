/** How the Graph page loads a view: the overview, or one node's neighbourhood
 * (#142). The success handling lives in the mutation's *options*, not in a
 * per-call callback: React StrictMode's dev unmount and remount detaches the
 * mutation's observer, and TanStack drops per-call callbacks from a detached
 * observer, which left the page on "Loading…". A request number drops the
 * answer to any request a later one replaced. */
import type { GraphEdge, GraphNode } from "@/lib/graph-view";

type Fetched = { nodes: GraphNode[]; relationships: GraphEdge[]; truncated: boolean };

/** A node's id, for its neighbourhood, or a document's nodes (#211). */
export type ViewCenter = string | { document: string };

export type Loaded = Fetched & {
  /** The whole graph's node count for an overview; null for a neighbourhood. */
  total: number | null;
  /** What this is a view of; null for an overview. */
  nodeId: ViewCenter | null;
};

export type LoadRequest = { nodeId: ViewCenter | null; request: number };

export function createGraphLoader({
  fetchOverview,
  fetchSubgraph,
  fetchDocument,
  onLoaded,
}: {
  fetchOverview: () => Promise<Fetched & { total_nodes: number }>;
  fetchSubgraph: (nodeId: string) => Promise<Fetched>;
  fetchDocument: (docId: string) => Promise<Fetched>;
  onLoaded: (loaded: Loaded) => void;
}) {
  let latest = 0;
  return {
    /** A node id opens its neighbourhood, a document its nodes, and null the
     * overview. */
    request(nodeId: ViewCenter | null): LoadRequest {
      latest += 1;
      return { nodeId, request: latest };
    },
    options: {
      mutationFn: async ({ nodeId }: LoadRequest): Promise<Loaded> => {
        if (nodeId !== null) {
          const found = typeof nodeId === "string" ? fetchSubgraph(nodeId) : fetchDocument(nodeId.document);
          return { ...(await found), total: null, nodeId };
        }
        const found = await fetchOverview();
        return { ...found, total: found.total_nodes, nodeId };
      },
      onSuccess: (loaded: Loaded, { request }: LoadRequest) => {
        if (request === latest) onLoaded(loaded);
      },
    },
  };
}
