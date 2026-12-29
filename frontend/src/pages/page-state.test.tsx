/** Each page keeps its state when the user moves to another tab and back,
 * and a reload starts it fresh (#141, ADR-0045).
 *
 * The pages are rendered to HTML, as the tests have no DOM. Leaving a page
 * unmounts it and drops nothing from the page-state store, so "coming back"
 * is a fresh render against the store as the user left it. A reload re-runs
 * every module (`vi.resetModules`), which gives the app a new, empty store. */
import { beforeEach, describe, expect, it, vi } from "vitest";

beforeEach(() => vi.resetModules());

type Seed = [queryKey: unknown[], data: unknown][];

/** The app's modules as one load of the page would see them. */
async function boot() {
  // One at a time: concurrent imports into a freshly reset module graph
  // sometimes left one half-loaded.
  const { renderToString } = await import("react-dom/server");
  const router = await import("react-router-dom");
  const query = await import("@tanstack/react-query");
  const confirm = await import("@/components/confirm-dialog");
  const { pageState } = await import("@/lib/page-state");

  /** Renders `element` at `url` (a history entry with `key`) with the given
   * server data already in the query cache. */
  function render(element: React.ReactElement, url: string, seed: Seed = [], path = "*", key = "entry") {
    const client = new query.QueryClient();
    for (const [queryKey, data] of seed) client.setQueryData(queryKey, data);
    const [pathname, search = ""] = url.split("?");
    const memory = router.createMemoryRouter([{ path, element }], {
      initialEntries: [{ pathname, search: search && `?${search}`, key }],
    });
    return renderToString(
      <query.QueryClientProvider client={client}>
        <confirm.ConfirmDialogProvider>
          <router.RouterProvider router={memory} />
        </confirm.ConfirmDialogProvider>
      </query.QueryClientProvider>,
    );
  }
  return { render, pageState };
}

const instance = {
  id: "inst-a",
  name: "Vault A",
  source_type: "obsidian",
  source_path: "/vault-a",
  sinks: ["neo4j"],
  last_config_id: "obsidian-default",
  job_count: 1,
};
const configs = { configs: [{ id: "obsidian-default", title: "Obsidian default", source_type: "obsidian", rule_count: 3 }] };

describe("Ingest", () => {
  const seed: Seed = [
    [["instances"], { instances: [instance] }],
    [["configs"], configs],
  ];
  const job = (status: string) => ({
    id: "job-1",
    instance_id: "inst-a",
    source_type: "obsidian",
    config_id: "obsidian-default",
    status,
    progress: status === "running" ? 0.4 : 1,
    doc_statuses: [],
    orphans: [],
    warnings: [],
    error: null,
  });

  async function leaveMidWizard() {
    const app = await boot();
    const { Ingest } = await import("@/pages/Ingest");
    app.render(<Ingest />, "/ingest", seed);
    // The user's choices, as the page's own setters leave them in the store.
    app.pageState.set("ingest.step", 3);
    app.pageState.set("ingest.draft", { name: "", sourceType: "obsidian", sourcePath: "/my-vault", sinks: ["neo4j"] });
    app.pageState.set("ingest.configId", "obsidian-default");
    return { ...app, Ingest };
  }

  it("comes back to the step, path and config the user left", async () => {
    const { render, Ingest } = await leaveMidWizard();
    const html = render(<Ingest />, "/ingest", seed);
    expect(html).toContain("Step 3 — Path &amp; config");
    expect(html).toContain('value="/my-vault"');
  });

  it("starts over after a reload", async () => {
    await leaveMidWizard();
    vi.resetModules();
    const { render } = await boot();
    const { Ingest } = await import("@/pages/Ingest");
    const html = render(<Ingest />, "/ingest", seed);
    expect(html).toContain("Step 1 — Type");
  });

  it("opens a new Run again link on its instance, not on the wizard the user left", async () => {
    const { render, Ingest } = await leaveMidWizard();
    const html = render(<Ingest />, "/ingest?instance_id=inst-a", seed, "*", "run-again-click");
    expect(html).toContain("Step 4 — Review &amp; run");
    expect(html).not.toContain("/my-vault");
  });

  it("shows the job the user was watching, checking its status before calling it current", async () => {
    const { render, pageState, Ingest } = await leaveMidWizard();
    pageState.set("ingest.jobId", "job-1");
    // The cache still holds the last poll from before the user left.
    const html = render(<Ingest />, "/ingest", [...seed, [["job", "job-1"], job("running")]]);
    expect(html).toContain("Checking status…");
    expect(html).not.toContain("Cancel job");
  });

  it("shows a finished job's final status", async () => {
    const { render, pageState, Ingest } = await leaveMidWizard();
    pageState.set("ingest.jobId", "job-1");
    const html = render(<Ingest />, "/ingest", [...seed, [["job", "job-1"], job("completed")]]);
    expect(html).toContain("Completed");
  });

  it("warns that a finished job found no documents, with a way to its rules", async () => {
    const { render, pageState, Ingest } = await leaveMidWizard();
    pageState.set("ingest.jobId", "job-1");
    const html = render(<Ingest />, "/ingest", [...seed, [["job", "job-1"], job("completed")]]);
    expect(html).toContain("no documents found");
    expect(html).toContain("Nothing was added to the graph.");
    expect(html).toContain('href="/rules/obsidian-default"');
  });
});

describe("Graph", () => {
  const view = {
    nodes: [
      { id: "n1", name: "Login requirement", type: "Requirement", properties: {} },
      { id: "n2", name: "Login page", type: "Document", properties: {} },
    ],
    edges: [{ id: "e1", from_id: "n1", to_id: "n2", type: "IMPLEMENTS", origin: "extracted", properties: {} }],
  };

  async function leaveWithAView() {
    const app = await boot();
    const { Graph } = await import("@/pages/Graph");
    app.render(<Graph />, "/graph");
    app.pageState.set("graph.view", view);
    app.pageState.set("graph.overview", { shown: 2, total: 900 });
    app.pageState.set("graph.search", "login");
    app.pageState.set("graph.showNames", false);
    app.pageState.set("graph.selectedEdge", "e1");
    return { ...app, Graph };
  }

  it("comes back to the loaded view, search, selection, notice and names toggle", async () => {
    const { render, Graph } = await leaveWithAView();
    const html = render(<Graph />, "/graph");
    expect(html).not.toContain("Loading…");
    expect(html).toContain('value="login"');
    expect(html).toContain("900");
    // The selected edge's panel is open.
    expect(html).toContain("implements");
    expect(html).toMatch(/<input[^>]*type="checkbox"(?![^>]*checked)[^>]*>/);
  });

  it("starts over after a reload", async () => {
    await leaveWithAView();
    vi.resetModules();
    const { render } = await boot();
    const { Graph } = await import("@/pages/Graph");
    const html = render(<Graph />, "/graph");
    expect(html).toContain("Loading…");
    expect(html).not.toContain('value="login"');
  });
});

describe("Rules", () => {
  const saved = {
    id: "obsidian-default",
    title: "Obsidian default",
    source_type: "obsidian",
    data: { folders: ["notes"] },
    json_schema: { type: "object", properties: { folders: { type: "array", items: { type: "string" } } } },
  };
  const preview = { entities: [{ id: "x", type: "Note", name: "Alpha", properties: {} }], relationships: [], warnings: [], unread_tables: [] };
  const seed: Seed = [
    [["configs"], configs],
    [["configs", "obsidian-default"], saved],
    [["configs", "obsidian-default", "samples"], { fixtures: ["a.md", "b.md"], accepts_upload: false }],
  ];

  async function leaveAfterPreview(previewedData: unknown) {
    const app = await boot();
    const { Rules } = await import("@/pages/Rules");
    const render = (url = "/rules/obsidian-default") => app.render(<Rules />, url, seed, "/rules/:configId?");
    render();
    app.pageState.set("rules:obsidian-default.sample", { fixtureId: "b.md" });
    app.pageState.set("rules:obsidian-default.preview", { result: preview, data: previewedData });
    app.pageState.set("rules:obsidian-default.drawerOpen", true);
    return { ...app, render };
  }

  it("comes back to the sample and preview the user left", async () => {
    const { render } = await leaveAfterPreview(saved.data);
    const html = render();
    // The sample is picked (Radix's Select draws its text only in a browser).
    expect(html).not.toContain("Choose a sample…");
    expect(html).not.toContain("Pick a sample and click Preview");
    expect(html).toContain("Hide table");
  });

  it("drops a preview of edits the user discarded on leaving", async () => {
    const { render } = await leaveAfterPreview({ folders: ["discarded edit"] });
    const html = render();
    expect(html).toContain("Pick a sample and click Preview");
  });

  it("starts over after a reload", async () => {
    await leaveAfterPreview(saved.data);
    vi.resetModules();
    const { render } = await boot();
    const { Rules } = await import("@/pages/Rules");
    const html = render(<Rules />, "/rules/obsidian-default", seed, "/rules/:configId?");
    expect(html).toContain("Pick a sample and click Preview");
  });
});

describe("Plugins", () => {
  const plugins = {
    plugins: [
      {
        id: "git",
        label: "Git",
        description: null,
        tier: "core",
        kind: "local",
        enabled: true,
        status: "crashed",
        exit_code: 1,
        log_tail: ["boom: port in use"],
        missing_credentials: [],
        credentials: [],
      },
    ],
  };

  it("comes back with the same plugin's output open, and a reload closes it", async () => {
    const app = await boot();
    const { Plugins } = await import("@/pages/Plugins");
    app.render(<Plugins />, "/plugins", [[["plugins"], plugins]]);
    app.pageState.set("plugins.expanded", "git");
    expect(app.render(<Plugins />, "/plugins", [[["plugins"], plugins]])).toContain("hide output");

    vi.resetModules();
    const reloaded = await boot();
    const { Plugins: Fresh } = await import("@/pages/Plugins");
    expect(reloaded.render(<Fresh />, "/plugins", [[["plugins"], plugins]])).toContain("show output");
  });
});
