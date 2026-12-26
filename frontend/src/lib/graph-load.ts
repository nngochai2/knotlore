/** How the Graph page loads a view: the overview, or one node's neighbourhood
 * (#142). The success handling lives in the mutation's *options*, not in a
 * per-call callback: React StrictMode's dev unmount and remount detaches the
 * mutation's observer, and TanStack drops per-call callbacks from a detached
 * observer, which left the page on "Loading…". A request number drops the
 * answer to any request a later one replaced. */
import type { GraphEdge, GraphNode } from "@/lib/graph-view";

type Fetched = { nodes: GraphNode[]; relationships: GraphEdge[]; truncated: boolean };

export type Loaded = Fetched & {
  /** The whole graph's node count for an overview; null for a neighbourhood. */
  total: number | null;
  /** The node whose neighbourhood this is; null for an overview. */
  nodeId: string | null;
};

export type LoadRequest = { nodeId: string | null; request: number };

export function createGraphLoader({
  fetchOverview,
  fetchSubgraph,
  onLoaded,
}: {
  fetchOverview: () => Promise<Fetched & { total_nodes: number }>;
  fetchSubgraph: (nodeId: string) => Promise<Fetched>;
  onLoaded: (loaded: Loaded) => void;
}) {
  let latest = 0;
  return {
    /** A node id opens its neighbourhood; null opens the overview. */
    request(nodeId: string | null): LoadRequest {
      latest += 1;
      return { nodeId, request: latest };
    },
    options: {
      mutationFn: async ({ nodeId }: LoadRequest): Promise<Loaded> => {
        if (nodeId !== null) return { ...(await fetchSubgraph(nodeId)), total: null, nodeId };
        const found = await fetchOverview();
        return { ...found, total: found.total_nodes, nodeId };
      },
      onSuccess: (loaded: Loaded, { request }: LoadRequest) => {
        if (request === latest) onLoaded(loaded);
      },
    },
  };
}
