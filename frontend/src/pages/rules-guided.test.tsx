/** The Rules page's guided questions and readable summary (#155), rendered
 * to HTML with the real schemas and default rules, in the Rules tab and in
 * the Ingest wizard's side panel. */
import { renderToString } from "react-dom/server";
import { createMemoryRouter, RouterProvider } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { beforeEach, describe, expect, it } from "vitest";

import { ConfirmDialogProvider } from "@/components/confirm-dialog";
import { RulesPanel } from "@/components/rules-panel";
import { settingsOf, type JsonSchema } from "@/lib/config-settings";
import fixture from "@/lib/config-schemas.fixture.json";
import { pageState } from "@/lib/page-state";
import { startGuided } from "@/lib/rules-page";
import { Rules } from "@/pages/Rules";

const SOURCE_TYPES = ["docx", "obsidian", "azure_devops"] as const;

function detail(sourceType: (typeof SOURCE_TYPES)[number]) {
  const { schema, template } = fixture[sourceType];
  return { id: sourceType, title: template.name, source_type: sourceType, data: template, json_schema: schema };
}

function render(
  sourceType: (typeof SOURCE_TYPES)[number],
  where: "tab" | "panel",
  saved: Omit<ReturnType<typeof detail>, "data"> & { data: object } = detail(sourceType),
) {
  const client = new QueryClient();
  client.setQueryData(["configs"], { configs: [{ id: saved.id, title: saved.title, source_type: sourceType }] });
  client.setQueryData(["configs", saved.id], saved);
  const element =
    where === "tab" ? (
      <Rules />
    ) : (
      <RulesPanel configId={saved.id} configs={[]} onClose={() => {}} onSaved={() => {}} />
    );
  const router = createMemoryRouter([{ path: "/rules/:configId", element }], {
    initialEntries: [`/rules/${saved.id}`],
  });
  return renderToString(
    <QueryClientProvider client={client}>
      <ConfirmDialogProvider>
        <RouterProvider router={router} />
      </ConfirmDialogProvider>
    </QueryClientProvider>,
  ).replaceAll("<!-- -->", "");
}

/** What a reader sees: the text between the tags. */
const visible = (html: string) => html.replace(/<[^>]*>/g, " ");

beforeEach(() => {
  for (const sourceType of SOURCE_TYPES) {
    for (const key of ["step", "openKey"]) pageState.delete(`rules:${sourceType}.${key}`);
  }
});

describe.each(["tab", "panel"] as const)("the Rules editor in the %s", (where) => {
  it.each(SOURCE_TYPES)("opens an existing %s config on its summary", (sourceType) => {
    const html = render(sourceType, where);
    expect(html).toContain("What Knotlore will do");
    expect(html).toContain("It will also…");
    expect(html).toContain("Start over");
    expect(html).toContain(`data-setting="name"`);
    expect(html).not.toContain("Question 1 of");
  });

  it.each(SOURCE_TYPES)("starts a new %s config on question 1", (sourceType) => {
    startGuided(sourceType, false);
    const html = render(sourceType, where);
    expect(html).toContain("Question 1 of");
    expect(html).toContain("What should this config be called?");
    expect(html).not.toContain("What Knotlore will do");
  });
});

describe("the summary", () => {
  it.each(SOURCE_TYPES)("shows no raw key of a %s config", (sourceType) => {
    const shown = visible(render(sourceType, "tab"));
    const keys = settingsOf(fixture[sourceType].schema as JsonSchema).flatMap((s) => s.path);
    for (const key of keys.filter((k) => k.includes("_"))) expect(shown).not.toContain(key);
    expect(shown).not.toMatch(/Wiql where|Ca bundle|Diff globs/);
  });

  it("has a chip for each value and rule, and says which use the default", () => {
    const html = render("azure_devops", "tab");
    for (const key of ["area_paths", "requirement_id.pattern", "code_roots", "auth", "verify_tls"]) {
      expect(html).toContain(`data-setting="${key}"`);
    }
    expect(html).toContain("REQ-123");
    expect(html).toContain("main: $/Project/Main/");
    expect(html).toContain("Using the default");

    const rules = render("docx", "tab");
    expect(rules).toContain('data-setting="category_signals/cs-integration"');
    expect(rules).toContain("category Integration");
  });

  it("lists a docx config's layouts, in order", () => {
    const saved = detail("docx");
    const layouts = [{ id: "ly-ferry", name: "Ferry tables", kind: "table", id_headers: ["Ref"] }];
    const shown = visible(render("docx", "tab", { ...saved, data: { ...saved.data, layouts } }));
    expect(shown).toContain("with these layouts, trying them in order");
    expect(shown).toContain("Ferry tables: table rows, ID under Ref, text in the next cell");
    expect(shown).not.toContain("each table row whose ID");
  });

  it("opens the editor for the chip's setting, with its help", () => {
    pageState.set("rules:azure_devops.openKey", "requirement_id.pattern");
    const html = render("azure_devops", "tab");
    expect(html).toContain('aria-label="Edit How requirement IDs look"');
    expect(html).toContain("links the work item to that requirement");
    expect(html).toContain("\\bREQ[-\\s]?(\\d+)\\b");
    expect(html).toContain("Reads as");
  });
});
