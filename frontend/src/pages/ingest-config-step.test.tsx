/** Ingest step 3 (#152): choose, preview and edit the config without
 * leaving the wizard. Pages are rendered to HTML, as the tests have no DOM;
 * the step's logic is tested in `lib/ingest-config.test.ts`. */
import { renderToString } from "react-dom/server";
import { createMemoryRouter, RouterProvider } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { beforeEach, describe, expect, it } from "vitest";

import { ConfirmDialogProvider } from "@/components/confirm-dialog";
import { RulesPanel } from "@/components/rules-panel";
import { folderPreviewKey } from "@/lib/ingest-config";
import { pageState } from "@/lib/page-state";
import { Ingest } from "@/pages/Ingest";

type Seed = [queryKey: readonly unknown[], data: unknown][];

function render(element: React.ReactElement, seed: Seed) {
  const client = new QueryClient();
  for (const [queryKey, data] of seed) client.setQueryData(queryKey, data);
  const router = createMemoryRouter([{ path: "*", element }], { initialEntries: ["/ingest"] });
  return text(
    renderToString(
      <QueryClientProvider client={client}>
        <ConfirmDialogProvider>
          <RouterProvider router={router} />
        </ConfirmDialogProvider>
      </QueryClientProvider>,
    ),
  );
}

/** The HTML without the comments React puts between adjacent text parts. */
function text(html: string): string {
  return html.replaceAll("<!-- -->", "");
}

const configs = {
  configs: [
    { id: "vault-rules", title: "Vault rules", source_type: "obsidian", rule_count: 12 },
    { id: "spec-rules", title: "Spec rules", source_type: "docx", rule_count: 5 },
  ],
};

function atStep3(draft: { sourceType: string; sourcePath: string }, configId = "") {
  pageState.set("ingest.step", 3);
  pageState.set("ingest.mode", "new");
  pageState.set("ingest.draft", { name: "", sinks: ["neo4j"], ...draft });
  pageState.set("ingest.configId", configId);
}

beforeEach(() => {
  for (const key of ["ingest.step", "ingest.mode", "ingest.draft", "ingest.configId", "ingest.previewDocument"]) {
    pageState.delete(key);
  }
});

describe("Ingest step 3", () => {
  it("asks for the path before listing configs", () => {
    atStep3({ sourceType: "obsidian", sourcePath: "" });
    const html = render(<Ingest />, [[["instances"], { instances: [] }], [["configs"], configs]]);
    expect(html).toContain("Enter the path to see the configs for this source.");
    expect(html).not.toContain("Vault rules");
  });

  it("lists the configs for the source type as cards, with the selected one's preview", () => {
    atStep3({ sourceType: "obsidian", sourcePath: "/my-vault" }, "vault-rules");
    const preview = {
      doc_id: "d",
      content_hash: "h",
      entities: [{ id: "n1", type: "TASK", name: "Fix Login Bug", origin: "explicit", rule_id: null, properties: {} }],
      relationships: [],
      folder: { documents: ["Tasks/Fix Login Bug.md", "Tasks/Other.md"], document: "Tasks/Fix Login Bug.md", entity_counts: { TASK: 7, TAG: 2 } },
    };
    const html = render(<Ingest />, [
      [["instances"], { instances: [{ id: "i", name: "Old", last_config_id: "vault-rules", last_run_at: "2026-12-20T10:00:00Z" }] }],
      [["configs"], configs],
      [folderPreviewKey("vault-rules", "/my-vault", null), preview],
    ]);
    expect(html).toContain("Vault rules");
    expect(html).toContain("12 rules");
    expect(html).toContain("last used");
    expect(html).not.toContain("Spec rules");
    expect(html).toMatch(/aria-pressed="true"[^>]*>.*?Vault rules/);
    expect(html).toContain("Edit rules");
    expect(html).toContain("Across 2 documents in your folder");
    expect(html).toContain("7 Task");
    expect(html).toContain("2 Tag");
    expect(html.replace(/<[^>]*>/g, "  ")).not.toMatch(/\b(TASK|TAG)\b/);
    expect(html).toContain("Fix Login Bug");
  });

  it("offers the default rules when the source type has no config", () => {
    atStep3({ sourceType: "obsidian", sourcePath: "/my-vault" });
    const html = render(<Ingest />, [
      [["instances"], { instances: [] }],
      [["configs"], { configs: [configs.configs[1]] }],
    ]);
    expect(html).toContain("Start from the default rules for this source");
  });

  it("makes suggesting from the folder the main action when the source has no config (#153)", () => {
    atStep3({ sourceType: "docx", sourcePath: "/specs" });
    const html = render(<Ingest />, [
      [["instances"], { instances: [] }],
      [["configs"], { configs: [configs.configs[0]] }],
    ]);
    const suggest = html.indexOf("Suggest rules from my folder");
    expect(suggest).toBeGreaterThan(-1);
    expect(suggest).toBeLessThan(html.indexOf("Start from the default rules for this source"));
  });

  it("offers suggesting as a secondary action beside existing configs", () => {
    atStep3({ sourceType: "obsidian", sourcePath: "/my-vault" }, "vault-rules");
    const html = render(<Ingest />, [[["instances"], { instances: [] }], [["configs"], configs]]);
    expect(html).toContain("Suggest from this folder");
    expect(html).not.toContain("Suggest rules from my folder");
  });

  it("doesn't suggest for an Azure DevOps project", () => {
    atStep3({ sourceType: "azure_devops", sourcePath: "https://ado.example.test/Collection/Project" });
    const html = render(<Ingest />, [
      [["instances"], { instances: [] }],
      [["configs"], configs],
    ]);
    expect(html).toContain("Start from the default rules for this source");
    expect(html).not.toContain("Suggest");
  });

  it("shows a missing folder's message", async () => {
    // Rendering can't run a request, so the failed preview is seeded the way
    // TanStack would hold it.
    atStep3({ sourceType: "obsidian", sourcePath: "/gone" }, "vault-rules");
    // A failed query would retry as the page mounts; here it stays failed.
    const client = new QueryClient({ defaultOptions: { queries: { retryOnMount: false } } });
    client.setQueryData(["instances"], { instances: [] });
    client.setQueryData(["configs"], configs);
    const { ApiError } = await import("@/api/http");
    const error = new ApiError(422, {
      detail: { error_code: "source_not_found", message: "Can't read the source folder: '/gone' (No such file)." },
    });
    await client
      .fetchQuery({ queryKey: folderPreviewKey("vault-rules", "/gone", null), queryFn: () => Promise.reject(error), retry: false })
      .catch(() => undefined);
    const router = createMemoryRouter([{ path: "*", element: <Ingest /> }], { initialEntries: ["/ingest"] });
    const html = text(
      renderToString(
        <QueryClientProvider client={client}>
          <ConfirmDialogProvider>
            <RouterProvider router={router} />
          </ConfirmDialogProvider>
        </QueryClientProvider>,
      ),
    );
    expect(html).toContain("Can&#x27;t read the source folder: &#x27;/gone&#x27;");
  });
});

describe("the Rules panel with a suggested draft (#153)", () => {
  const suggested = {
    detail: {
      id: "team-vault-rules-suggested",
      title: "Team vault rules (suggested)",
      source_type: "obsidian",
      data: { name: "Team vault rules (suggested)", tags_folder: "Tags", rel_keywords: { references: "REFERENCES" } },
      json_schema: { type: "object", properties: { tags_folder: { type: "string" } } },
    },
    suggestions: [
      {
        id: "heading:references",
        label: "## References → REFERENCES",
        evidence: "heading `## References`: links under it in 168 of 176 notes (95%) → REFERENCES",
        sample_count: 0, samples: [], prefixes: [], doubt: "", likely: true, applied: true,
        path: ["rel_keywords", "references"],
        value: "REFERENCES",
      },
      {
        id: "keyword:builds on",
        label: "“builds on” → EXTENDS",
        evidence: "phrase `builds on` before links in 1 note → EXTENDS",
        sample_count: 0, samples: [], prefixes: [], doubt: "", likely: true, applied: false,
        path: ["rel_keywords", "builds on"],
        value: "EXTENDS",
      },
    ],
    unmapped: [{ subject: "Java/", reason: "no_matching_type", evidence: "`Java/`: 25 notes, no matching type" }],
    notice: "Only part of your folder was read: 2,000 of 3,412 notes. The suggestions are based on those.",
    sourcePath: "/team-vault",
  };

  it("opens the unsaved draft with its evidence, unticked suggestions and findings", () => {
    const html = render(
      <RulesPanel suggested={suggested} configs={configs.configs} onClose={() => {}} onSaved={() => {}} />,
      [],
    );
    expect(html).toContain("Suggested rules");
    expect(html).toContain("Nothing is saved until you click Save");
    expect(html).toContain("Team vault rules (suggested)");
    expect(html).toContain("Not saved yet");
    // The evidence, with its code parts.
    expect(html).toContain("<code");
    expect(html).toContain("168 of 176 notes");
    // The uncertain suggestion is there, unticked.
    expect(html).toMatch(/role="checkbox" aria-checked="false"[^>]*id="suggestion-keyword:builds on"/);
    expect(html).toContain("“builds on” → EXTENDS");
    // What matches no type, and the sampling notice.
    expect(html).toContain("No matching type");
    expect(html).toContain("25 notes, no matching type");
    expect(html).toContain("Only part of your folder was read");
    // No sample picker: it previews against the folder.
    expect(html).toContain('aria-label="Document in your folder"');
  });
});

describe("the Rules panel", () => {
  it("opens the Rules editor for the config over the page", () => {
    const saved = {
      id: "vault-rules",
      title: "Vault rules",
      source_type: "obsidian",
      data: { tags_folder: "Tags" },
      json_schema: { type: "object", properties: { tags_folder: { type: "string" } } },
    };
    const html = render(
      <RulesPanel configId="vault-rules" configs={configs.configs} onClose={() => {}} onSaved={() => {}} />,
      [
        [["configs", "vault-rules"], saved],
        [["configs", "vault-rules", "samples"], { fixtures: [], accepts_upload: true }],
      ],
    );
    expect(html).toContain('role="dialog"');
    expect(html).toContain("Edit rules");
    expect(html).toContain("Vault rules");
    expect(html).toContain("Pick a sample and click Preview");
  });
});
