import { describe, expect, it } from "vitest";
import { workspaceCommands } from "@/lib/workspace";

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
