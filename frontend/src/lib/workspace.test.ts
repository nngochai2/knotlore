import { describe, expect, it } from "vitest";
import { searchShortcut, workspaceCommands, type ShortcutKey } from "@/lib/workspace";

const instances = [{ id: "one", name: "Billing spec", source_type: "docx", source_path: "/private" }];
const configs = [{ id: "with#fragment", title: "Billing requirements" }];
const nodes = [{ id: "1", name: "Dashboard", type: "SOURCE_FILE", properties: { private: "unrelated" } }];

describe("workspace commands", () => {
  it("offers the five pages in rail order and Add source without a backend", () => {
    expect(workspaceCommands("", [], [], []).map((c) => c.to)).toEqual([
      "/", "/graph", "/rules", "/instances", "/plugins", "/ingest",
    ]);
    expect(workspaceCommands("Ingest", [], [], [])[0].name).toBe("Add source");
  });

  it("ranks exact names first and keeps instance and config links separate", () => {
    const results = workspaceCommands(" BILLING ", instances, configs, [{ ...nodes[0], name: "Billing" }]);
    expect(results.map((c) => c.to)).toEqual(["/graph", "/instances/one", "/rules/with%23fragment"]);
    expect(results[0]).toMatchObject({ nodeId: "1", hint: "Source file" });
    expect(results[0]).not.toHaveProperty("properties");
    expect(results[1]).not.toHaveProperty("source_path");
    expect(workspaceCommands("private", instances, configs, [])).toEqual([]);
  });

  it("keeps server hits for identifiers absent from the name, even for untyped nodes", () => {
    const results = workspaceCommands("#42", [], [], [{ ...nodes[0], type: null }]);
    expect(results).toMatchObject([{ name: "Dashboard", hint: "Node", to: "/graph", nodeId: "1" }]);
  });
});

describe("the search shortcuts", () => {
  const press = (key: string, more: Partial<ShortcutKey> = {}): ShortcutKey => ({
    key,
    ctrlKey: false,
    metaKey: false,
    shiftKey: false,
    altKey: false,
    repeat: false,
    isComposing: false,
    defaultPrevented: false,
    ...more,
  });
  const page = { searchOpen: false, inField: false, overlayOpen: false };
  const field = { ...page, inField: true };

  it("opens on Ctrl K, Cmd K and / from the page", () => {
    for (const event of [press("k", { ctrlKey: true }), press("K", { metaKey: true }), press("/")]) {
      expect(searchShortcut(event, page)).toBe("open");
    }
  });

  it("opens on Ctrl/Cmd K from inside a field, where / is typed", () => {
    expect(searchShortcut(press("k", { ctrlKey: true }), field)).toBe("open");
    expect(searchShortcut(press("k", { metaKey: true }), field)).toBe("open");
    expect(searchShortcut(press("/"), field)).toBeNull();
  });

  it("stays out of the way of a dialog or an open list", () => {
    expect(searchShortcut(press("k", { ctrlKey: true }), { ...page, overlayOpen: true })).toBeNull();
  });

  it("closes on Ctrl K once open, and takes / as text", () => {
    const open = { searchOpen: true, inField: true, overlayOpen: true };
    expect(searchShortcut(press("k", { ctrlKey: true }), open)).toBe("close");
    expect(searchShortcut(press("/"), open)).toBeNull();
  });
});
