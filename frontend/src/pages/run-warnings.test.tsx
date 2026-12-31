/** Warnings about a whole run (#196), on the two pages that show a job's
 * result. The pages are rendered to HTML, as the tests have no DOM. */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderToString } from "react-dom/server";
import { createMemoryRouter, RouterProvider } from "react-router-dom";
import { beforeEach, describe, expect, it } from "vitest";

import { ConfirmDialogProvider } from "@/components/confirm-dialog";
import { pageState } from "@/lib/page-state";
import { Ingest } from "@/pages/Ingest";
import { InstanceDetail } from "@/pages/InstanceDetail";

const source = {
  id: "a",
  name: "Vault A",
  source_type: "obsidian",
  source_path: "/vault-a",
  sinks: ["neo4j"],
  last_config_id: "obsidian-default",
  job_count: 1,
  last_status: null,
};

const WARNINGS = ["Older commits were left out.", "This clone is shallow."];

const job = (warnings: string[]) => ({
  id: "job-1",
  instance_id: "a",
  source_type: "obsidian",
  config_id: "obsidian-default",
  status: "completed",
  progress: 1,
  doc_statuses: [{ doc_id: "d", outcome: "skipped", error: null, warning: null, label: "Notes/a.md" }],
  orphans: [],
  warnings,
  error: null,
  created_at: "2026-01-01T00:00:00Z",
});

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

function watching(warnings: string[]) {
  const seed: [unknown[], unknown][] = [
    [["instances"], { instances: [source] }],
    [["job", "job-1"], job(warnings)],
  ];
  read(<Ingest />, "/ingest", seed);
  pageState.set("ingest.jobId", "job-1");
  return read(<Ingest />, "/ingest", seed);
}

function history(warnings: string[]) {
  const seed: [unknown[], unknown][] = [
    [["instance", "a"], source],
    [["jobs", "forInstance", "a", `${source.job_count}:${source.last_status}`], { jobs: [job(warnings)], total: 1 }],
  ];
  return read(<InstanceDetail />, "/instances/a?tab=runs", seed, "/instances/:id");
}

beforeEach(() => pageState.claim("ingest", String(Math.random())));

describe("warnings about a whole run", () => {
  it("shows them on the job being watched, though every document was skipped", () => {
    const text = watching(WARNINGS);
    for (const warning of WARNINGS) expect(text).toContain(warning);
  });

  it("shows them in a source's job history, on a run that still counts as completed", () => {
    const text = history(WARNINGS);
    for (const warning of WARNINGS) expect(text).toContain(warning);
    expect(text).toContain("completed");
  });

  it("adds nothing to a run without any", () => {
    expect(watching([]) + history([])).not.toContain("Warning:");
  });
});
