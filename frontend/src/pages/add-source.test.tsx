/** Step 3 with uploaded files (#213). Pages are rendered to HTML, as the
 * tests have no DOM: leaving and coming back is a fresh render against the
 * page-state store and the uploads, which live outside the page. */
import { renderToString } from "react-dom/server";
import { createMemoryRouter, RouterProvider } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it } from "vitest";

import { uploads } from "@/api/uploads";
import { ConfirmDialogProvider } from "@/components/confirm-dialog";
import { useAddSource } from "@/hooks/use-add-source";
import { pageState } from "@/lib/page-state";
import { Ingest } from "@/pages/Ingest";
import { InstanceDetail } from "@/pages/InstanceDetail";
import { Instances } from "@/pages/Instances";

type Seed = [queryKey: readonly unknown[], data: unknown][];

const SERVER_PATH = "/data/uploads/abc123";

const source = {
  id: "abc123",
  name: "Booking specs",
  source_type: "docx",
  source_path: SERVER_PATH,
  sinks: ["neo4j"],
  uploads: true,
  job_count: 0,
  last_config_id: null,
};
const seed: Seed = [
  [["instances"], { instances: [source] }],
  [["configs"], { configs: [{ id: "spec-rules", title: "Spec rules", source_type: "docx", rule_count: 5 }] }],
  [["instance", "abc123"], source],
  [["uploadState", "abc123", "wizard"], { names: ["a.docx"], removes_at: "2030-01-31T12:00:00+00:00" }],
  [
    ["documents", "abc123", "wizard"],
    { documents: [{ doc_id: "file:1", file_id: "1", label: "a.docx" }], counts: { all: 1 } },
  ],
];

function render(url = "/ingest", data = seed) {
  const client = new QueryClient();
  for (const [queryKey, value] of data) client.setQueryData(queryKey, value);
  const router = createMemoryRouter([{ path: "*", element: <Ingest /> }], { initialEntries: [url] });
  return renderToString(
    <QueryClientProvider client={client}>
      <ConfirmDialogProvider>
        <RouterProvider router={router} />
      </ConfirmDialogProvider>
    </QueryClientProvider>,
  ).replaceAll("<!-- -->", "");
}

function atStep3(uploadId: string | null) {
  pageState.set("ingest.step", 3);
  pageState.set("ingest.draft", { name: "", sourceType: "docx", sourcePath: "", sinks: ["neo4j"] });
  pageState.set("ingest.uploadId", uploadId);
}

beforeEach(() => {
  for (const key of ["step", "mode", "draft", "configId", "place", "uploadId", "instanceId", "resumedUpload"]) {
    pageState.delete(`ingest.${key}`);
  }
});
afterEach(() => uploads.stop("abc123"));

describe("step 3 for Word documents", () => {
  it("offers uploading first, beside a folder on the server", () => {
    atStep3(null);
    const html = render();
    expect(html).toContain("Step 3 — Files &amp; rules");
    expect(html).toContain("Upload files");
    expect(html).toContain("Use a folder on the server");
    expect(html).not.toContain('id="source-path"');
    // Nothing to suggest rules from yet.
    expect(html).not.toContain("Spec rules");
  });

  it("comes back to the files, the removal date and the rules, without naming a path", () => {
    atStep3("abc123");
    const html = render();
    expect(html).toContain("a.docx");
    expect(html).toContain("If you don&#x27;t run it, this source is removed on 31 January 2030.");
    expect(html).toContain("Spec rules");
    expect(html).not.toContain(SERVER_PATH);
  });

  it("comes back during an upload to what is still on its way, with no rules yet", () => {
    atStep3("abc123");
    uploads.add("abc123", [{ file: { name: "b.docx", size: 10 } as File, replace: false }]);
    const html = render();
    expect(html).toContain("Waiting for 1 file of 1.");
    expect(html).toContain("Stop and continue without them");
    expect(html).not.toContain("Spec rules");
  });
});

it("leaves the uploads going when the wizard turns to another source", () => {
  uploads.add("abc123", [{ file: { name: "b.docx", size: 10 } as File, replace: false }]);
  pageState.set("ingest.uploadId", "abc123");
  // No DOM to pick with: this does what the source picker does.
  function Switch() {
    useAddSource({
      draft: { name: "", sourceType: "docx", sourcePath: "", sinks: ["neo4j"] },
      isExisting: false,
      selectedInstanceId: "",
      selectedInstance: undefined,
    }).forget();
    return null;
  }

  renderToString(
    <QueryClientProvider client={new QueryClient()}>
      <Switch />
    </QueryClientProvider>,
  );

  expect(pageState.get("ingest.uploadId")).toBeNull();
  expect(uploads.items("abc123").map((i) => i.state)).toEqual(["arriving"]);
});

describe("the server's data folder", () => {
  it("isn't named on Review & run", () => {
    atStep3("abc123");
    pageState.set("ingest.step", 4);
    pageState.set("ingest.configId", "spec-rules");
    const html = render();
    expect(html).toContain("1 uploaded file");
    expect(html).not.toContain(SERVER_PATH);
  });

  it("isn't named on an unrun source's page or in the list of sources", () => {
    const ran = { ...source, created_at: "2027-01-01T00:00:00Z", last_status: null, last_run_at: null };
    const data: Seed = [...seed, [["instance", "abc123"], ran], [["instances"], { instances: [ran] }]];
    for (const [path, element, url] of [
      ["/instances/:id", <InstanceDetail key="one" />, "/instances/abc123"],
      ["/instances", <Instances key="all" />, "/instances"],
    ] as const) {
      const client = new QueryClient();
      for (const [queryKey, value] of data) client.setQueryData(queryKey, value);
      const router = createMemoryRouter([{ path, element }], { initialEntries: [url] });
      const html = renderToString(
        <QueryClientProvider client={client}>
          <ConfirmDialogProvider>
            <RouterProvider router={router} />
          </ConfirmDialogProvider>
        </QueryClientProvider>,
      );
      expect(html).toContain("Booking specs");
      expect(html).not.toContain(SERVER_PATH);
    }
  });
});
