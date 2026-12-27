/** The UI calls an Instance a Source (ADR-0047): no page a user reads says
 * "Instance". Code, API, URLs and stored data keep the old name. */
import { renderToString } from "react-dom/server";
import { createMemoryRouter, RouterProvider } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { beforeEach, describe, expect, it } from "vitest";

import { ApiError } from "@/api/http";
import { ConfirmDialogProvider } from "@/components/confirm-dialog";
import { folderChangeProblem } from "@/lib/folder-change";
import { pageState } from "@/lib/page-state";
import { Ingest } from "@/pages/Ingest";
import { InstanceDetail } from "@/pages/InstanceDetail";
import { Instances } from "@/pages/Instances";

const source = {
  id: "a",
  name: "Billing spec",
  source_type: "docx",
  source_path: "/specs",
  sinks: ["neo4j"],
  last_config_id: null,
  last_run_at: null,
  last_status: null,
  last_job_outcomes: null,
  job_count: 1,
};

/** What a reader sees of `element` at `url`, with this server data. */
function read(element: React.ReactElement, url: string, seed: [unknown[], unknown][], path = "*") {
  const client = new QueryClient();
  for (const [key, data] of seed) client.setQueryData(key, data);
  const router = createMemoryRouter([{ path, element }], { initialEntries: [url] });
  return renderToString(
    <QueryClientProvider client={client}>
      <ConfirmDialogProvider>
        <RouterProvider router={router} />
      </ConfirmDialogProvider>
    </QueryClientProvider>,
  )
    .replaceAll("<!-- -->", "")
    .replace(/<[^>]*>/g, "  ");
}

const listed = (instances: unknown[]): [unknown[], unknown][] => [[["instances"], { instances }]];

beforeEach(() => pageState.claim("ingest", String(Math.random())));

describe("the UI's name for an Instance", () => {
  it("is Source on the list, empty or not", () => {
    for (const instances of [[], [source]]) {
      const text = read(<Instances />, "/instances", listed(instances));
      expect(text).not.toMatch(/instance/i);
      expect(text).toContain("Sources");
    }
  });

  it("is Source on one source's page", () => {
    const seed: [unknown[], unknown][] = [[["instance", "a"], source]];
    const text = read(<InstanceDetail />, "/instances/a", seed, "/instances/:id");
    expect(text).not.toMatch(/instance/i);
    expect(text).toContain("All sources");
  });

  it("is Source on every step of adding one, under the header button's name", () => {
    for (const step of [1, 2, 3, 4]) {
      read(<Ingest />, "/ingest", listed([source]));
      pageState.set("ingest.step", step);
      const text = read(<Ingest />, "/ingest", listed([source]));
      expect([step, text.match(/instance\w*/gi)]).toEqual([step, null]);
      expect(text).toContain("Add source");
    }
  });

  it("calls running an existing source again that, not adding one", () => {
    const text = read(<Ingest />, "/ingest?instance_id=a", listed([source]));
    expect(text).toContain("Run again");
    expect(text).not.toContain("Add source");
  });

  it("is Source when a folder change is refused", () => {
    for (const detail of ["A job is running for this instance", { message: "x", existing_instance_id: null }]) {
      expect(folderChangeProblem(new ApiError(409, { detail }))?.message).not.toMatch(/instance/i);
    }
  });
});
