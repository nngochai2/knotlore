import { MutationObserver, QueryClient } from "@tanstack/react-query";
import { describe, expect, it } from "vitest";

import { createGraphLoader, type Loaded } from "@/lib/graph-load";

type Subgraph = { nodes: never[]; relationships: never[]; truncated: boolean };
const subgraph = (truncated = false): Subgraph => ({ nodes: [], relationships: [], truncated });

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((r) => (resolve = r));
  return { promise, resolve };
}

function setup(fetches: { overview?: () => Promise<unknown>; subgraph?: (id: string) => Promise<unknown>; document?: (id: string) => Promise<unknown> } = {}) {
  const loaded: Loaded[] = [];
  const loader = createGraphLoader({
    fetchOverview: (fetches.overview ?? (async () => ({ ...subgraph(true), total_nodes: 900 }))) as never,
    fetchSubgraph: (fetches.subgraph ?? (async () => subgraph())) as never,
    fetchDocument: (fetches.document ?? (async () => subgraph())) as never,
    onLoaded: (result) => loaded.push(result),
  });
  const observer = new MutationObserver(new QueryClient(), loader.options);
  return { loader, loaded, observer };
}

describe("createGraphLoader", () => {
  it("reports an overview with the graph's node count", async () => {
    const { loader, loaded, observer } = setup();
    observer.subscribe(() => {});

    await observer.mutate(loader.request(null));

    expect(loaded).toHaveLength(1);
    expect(loaded[0]).toMatchObject({ truncated: true, total: 900 });
  });

  it("reports a node's neighbourhood with no node count", async () => {
    const { loader, loaded, observer } = setup();
    observer.subscribe(() => {});

    await observer.mutate(loader.request("n1"));

    expect(loaded[0]).toMatchObject({ truncated: false, total: null });
  });

  it("opens a document's nodes, with no node count", async () => {
    const asked: string[] = [];
    const { loader, loaded, observer } = setup({
      document: async (id) => {
        asked.push(id);
        return subgraph(true);
      },
    });
    observer.subscribe(() => {});

    await observer.mutate(loader.request({ document: "d1" }));

    expect(asked).toEqual(["d1"]);
    expect(loaded[0]).toMatchObject({ truncated: true, total: null, nodeId: { document: "d1" } });
  });

  it("still reports when the page unmounts and remounts mid-request, as StrictMode does in dev", async () => {
    const slow = deferred<unknown>();
    const { loader, loaded, observer } = setup({ overview: () => slow.promise });
    const unsubscribe = observer.subscribe(() => {});
    const done = observer.mutate(loader.request(null));

    unsubscribe();
    observer.subscribe(() => {});
    slow.resolve({ ...subgraph(), total_nodes: 3 });
    await done;

    expect(loaded).toHaveLength(1);
  });

  it("drops the answer to a request that a later one replaced", async () => {
    const first = deferred<unknown>();
    const { loader, loaded, observer } = setup({
      overview: () => first.promise,
      subgraph: async () => subgraph(true),
    });
    observer.subscribe(() => {});

    const overview = observer.mutate(loader.request(null));
    await observer.mutate(loader.request("n1"));
    first.resolve({ ...subgraph(), total_nodes: 3 });
    await overview;

    expect(loaded).toHaveLength(1);
    expect(loaded[0]).toMatchObject({ truncated: true, total: null });
  });
});
