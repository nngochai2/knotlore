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
  center: ViewCenter | null;
};

export type LoadRequest = { center: ViewCenter | null; request: number };

/** Reads what a view is centred on. */
export function fetchCenter(
  center: ViewCenter,
  api: { fetchSubgraph: (nodeId: string) => Promise<Fetched>; fetchDocument: (docId: string) => Promise<Fetched> },
): Promise<Fetched> {
  return typeof center === "string" ? api.fetchSubgraph(center) : api.fetchDocument(center.document);
}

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
    request(center: ViewCenter | null): LoadRequest {
      latest += 1;
      return { center, request: latest };
    },
    options: {
      mutationFn: async ({ center }: LoadRequest): Promise<Loaded> => {
        if (center !== null) {
          return { ...(await fetchCenter(center, { fetchSubgraph, fetchDocument })), total: null, center };
        }
        const found = await fetchOverview();
        return { ...found, total: found.total_nodes, center };
      },
      onSuccess: (loaded: Loaded, { request }: LoadRequest) => {
        if (request === latest) onLoaded(loaded);
      },
    },
  };
}
