import { QueryClient } from "@tanstack/react-query";
import { describe, expect, it, vi } from "vitest";

import {
  closeRulesPanel,
  configCards,
  configStepReady,
  folderPreviewKey,
  folderPreviewSummary,
  instanceNameFor,
  newInstanceRequest,
  newConfigId,
  previewDocumentFor,
  rulesSaved,
  startFromDefaultRules,
} from "@/lib/ingest-config";

const configs = [
  { id: "vault-a", title: "Vault A rules", source_type: "obsidian", rule_count: 12 },
  { id: "specs", title: "Spec rules", source_type: "docx", rule_count: 5 },
  { id: "vault-b", title: "Vault B rules", source_type: "obsidian", rule_count: 3 },
  { id: "vault-c", title: "Another vault", source_type: "obsidian", rule_count: 0 },
];

describe("configCards", () => {
  it("lists only the configs for the source type, most recently used first", () => {
    const instances = [
      { last_config_id: "vault-b", last_run_at: "2026-12-20T10:00:00Z" },
      { last_config_id: "vault-a", last_run_at: "2026-12-01T10:00:00Z" },
      { last_config_id: "vault-b", last_run_at: "2026-12-25T10:00:00Z" },
      { last_config_id: "specs", last_run_at: "2026-12-26T10:00:00Z" },
      { last_config_id: null, last_run_at: null },
    ];
    expect(configCards(configs, "obsidian", instances)).toEqual([
      { id: "vault-b", title: "Vault B rules", ruleCount: 3, lastUsedAt: "2026-12-25T10:00:00Z" },
      { id: "vault-a", title: "Vault A rules", ruleCount: 12, lastUsedAt: "2026-12-01T10:00:00Z" },
      // Never used: by title.
      { id: "vault-c", title: "Another vault", ruleCount: 0, lastUsedAt: null },
    ]);
  });

  it("is empty for a source type with no configs", () => {
    expect(configCards(configs, "azure_devops", [])).toEqual([]);
  });
});

describe("configStepReady", () => {
  it("needs the source type, a destination and a path", () => {
    const draft = { sourceType: "obsidian", sinks: ["neo4j"], sourcePath: "/vault" };
    expect(configStepReady(draft)).toBe(true);
    expect(configStepReady({ ...draft, sourcePath: "  " })).toBe(false);
    expect(configStepReady({ ...draft, sinks: [] })).toBe(false);
    expect(configStepReady({ ...draft, sourceType: "" })).toBe(false);
  });
});

describe("newInstanceRequest", () => {
  it("sends the path without the spaces around it", () => {
    const draft = { name: " ", sourceType: "obsidian", sourcePath: " /sources/My Vault ", sinks: ["neo4j"] };
    expect(newInstanceRequest(draft)).toEqual({
      name: undefined,
      source_type: "obsidian",
      source_path: "/sources/My Vault",
      sinks: ["neo4j"],
    });
  });
});

describe("instanceNameFor", () => {
  it("is the name typed, or what the backend would call the Instance", () => {
    expect(instanceNameFor({ name: " My vault ", sourceType: "obsidian", sourcePath: "/v" })).toBe("My vault");
    expect(instanceNameFor({ name: "", sourceType: "obsidian", sourcePath: "D:\\Vault\\" })).toBe(
      "Obsidian vault — Vault",
    );
    expect(instanceNameFor({ name: "", sourceType: "docx", sourcePath: "/home/me/specs" })).toBe(
      "Documents folder — specs",
    );
  });
});

describe("newConfigId", () => {
  it("is a valid config id from the name, not one already taken", () => {
    expect(newConfigId("My Vault", [])).toBe("my-vault");
    expect(newConfigId("My Vault", ["my-vault", "my-vault-2"])).toBe("my-vault-3");
    expect(newConfigId("Obsidian vault — 6 - Main Notes", [])).toBe("obsidian-vault-6-main-notes");
    expect(newConfigId("—", [])).toBe("config");
    expect(newConfigId("..", [])).toBe("config");
  });
});

describe("folderPreviewKey", () => {
  it("is under the config, so saving it refreshes the preview", () => {
    expect(folderPreviewKey("vault-a", "/vault", null).slice(0, 3)).toEqual(["configs", "vault-a", "folder-preview"]);
    expect(folderPreviewKey("vault-a", "/vault", "a.md")).not.toEqual(folderPreviewKey("vault-b", "/vault", "a.md"));
  });
});

describe("previewDocumentFor", () => {
  it("keeps the picked document only for the folder it was picked in", () => {
    expect(previewDocumentFor({ sourcePath: "/vault", document: "a.md" }, "/vault")).toBe("a.md");
    expect(previewDocumentFor({ sourcePath: "/vault", document: "a.md" }, "/other")).toBeNull();
    expect(previewDocumentFor(null, "/vault")).toBeNull();
  });
});

describe("folderPreviewSummary", () => {
  it("counts by type, most first, and samples a few nodes from the document", () => {
    const summary = folderPreviewSummary({
      doc_id: "d",
      content_hash: "h",
      warnings: [],
      unread_tables: [],
      entities: Array.from({ length: 8 }, (_, i) => ({
        id: `e${i}`,
        type: "TASK",
        name: `Task ${i}`,
        origin: "explicit",
        rule_id: null,
        properties: {},
      })),
      relationships: [],
      folder: { documents: ["a.md", "b.md"], document: "a.md", entity_counts: { TAG: 2, TASK: 9 }, layouts: [], missed: { total: 0, items: [] }, other_form: { total: 0, items: [] }, documents_to_check: [] },
    });
    expect(summary.documentCount).toBe(2);
    expect(summary.counts).toEqual([
      ["TASK", 9],
      ["TAG", 2],
    ]);
    expect(summary.sample.map((e) => e.name)).toEqual(["Task 0", "Task 1", "Task 2", "Task 3", "Task 4"]);
    expect(summary.moreInDocument).toBe(3);
  });
});

describe("closeRulesPanel", () => {
  it("closes at once without unsaved edits", async () => {
    const confirm = vi.fn();
    expect(await closeRulesPanel(false, "Vault rules", confirm)).toBe(true);
    expect(confirm).not.toHaveBeenCalled();
  });

  it("asks first with unsaved edits, as the Rules page does", async () => {
    const confirm = vi.fn().mockResolvedValue(false);
    expect(await closeRulesPanel(true, "Vault rules", confirm)).toBe(false);
    expect(confirm).toHaveBeenCalledWith({
      title: "Discard unsaved changes?",
      description: "Your edits to Vault rules haven't been saved.",
      confirmLabel: "Discard",
    });
    confirm.mockResolvedValue(true);
    expect(await closeRulesPanel(true, "Vault rules", confirm)).toBe(true);
  });
});

describe("rulesSaved", () => {
  it("keeps the saved config selected, closes the panel and refreshes its preview", async () => {
    const queryClient = new QueryClient();
    queryClient.setQueryData(folderPreviewKey("vault-a", "/vault", null), { stale: true });
    queryClient.setQueryData(folderPreviewKey("vault-b", "/vault", null), { other: true });
    const selectConfig = vi.fn();
    const closePanel = vi.fn();

    await rulesSaved({ queryClient, selectConfig, closePanel }, "vault-a");

    expect(selectConfig).toHaveBeenCalledWith("vault-a");
    expect(closePanel).toHaveBeenCalled();
    expect(queryClient.getQueryState(folderPreviewKey("vault-a", "/vault", null))?.isInvalidated).toBe(true);
    expect(queryClient.getQueryState(folderPreviewKey("vault-b", "/vault", null))?.isInvalidated).toBe(false);
  });
});

describe("startFromDefaultRules", () => {
  it("saves the source type's template as a config named after the Instance, selects it and opens it", async () => {
    const template = { name: "Default vault rules", include_folders: ["Notes"] };
    const getTemplate = vi.fn().mockResolvedValue({ source_type: "obsidian", data: template });
    const created = { id: "my-vault", title: "My vault", source_type: "obsidian" };
    const createConfig = vi.fn().mockResolvedValue(created);
    const selectConfig = vi.fn();
    const openPanel = vi.fn();

    const result = await startFromDefaultRules(
      { getTemplate, createConfig, selectConfig, openPanel },
      { sourceType: "obsidian", instanceName: "My vault", takenIds: ["other"] },
    );

    expect(getTemplate).toHaveBeenCalledWith("obsidian");
    expect(createConfig).toHaveBeenCalledWith({
      id: "my-vault",
      source_type: "obsidian",
      data: { name: "My vault", include_folders: ["Notes"] },
    });
    expect(selectConfig).toHaveBeenCalledWith("my-vault");
    expect(openPanel).toHaveBeenCalledWith("my-vault");
    expect(result).toBe(created);
  });
});
