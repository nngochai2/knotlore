import { describe, expect, it } from "vitest";

import { displaySourcePath, sourceLabel, sourcePathHint, sourcePathPlaceholder } from "./registry";

describe("sourceLabel", () => {
  it("calls the docx source Word documents in the wizard", () => {
    expect(sourceLabel("docx")).toBe("Word documents");
  });
});

describe("displaySourcePath", () => {
  it("drops the fixture: scheme and says the path is sample data", () => {
    expect(displaySourcePath("fixture:/app/sample/azure_devops")).toEqual({
      path: "/app/sample/azure_devops",
      sample: true,
    });
  });

  it("leaves any other path alone", () => {
    expect(displaySourcePath("https://server/collection/project")).toEqual({
      path: "https://server/collection/project",
      sample: false,
    });
    expect(displaySourcePath("/data/vault")).toEqual({ path: "/data/vault", sample: false });
  });
});

const docker = {
  sources_path: "/sources",
  sources_host: "./sources",
  sources_setting: "KNOTLORE_SOURCES",
  sample_path: "/app/sample",
};

describe("sourcePathHint (#139)", () => {
  it("names the machine outside Docker", () => {
    expect(sourcePathHint("obsidian", null)).toMatch(/^Resolved on the machine running Knotlore\./);
    expect(sourcePathHint("obsidian", null)).not.toContain("/sources");
  });

  it("in Docker, says where to put a folder on the host and how to enter it", () => {
    const hint = sourcePathHint("obsidian", docker);
    expect(hint).toContain("KNOTLORE_SOURCES");
    expect(hint).toContain("./sources");
    expect(hint).toContain("/sources/<name>");
    expect(hint).toContain("/app/sample/vault");
  });

  it("in Docker without the mount, says to mount the folder", () => {
    const hint = sourcePathHint("docx", { ...docker, sources_path: null, sources_host: null });
    expect(hint).toContain("mount");
    expect(hint).not.toContain("/sources/<name>");
  });

  it("leaves a tracker project's URL alone", () => {
    expect(sourcePathHint("azure_devops", docker)).toBe(sourcePathHint("azure_devops", null));
  });
});

describe("sourcePathPlaceholder (#139)", () => {
  it("is a path under the mount in Docker", () => {
    expect(sourcePathPlaceholder("obsidian", docker)).toBe("/sources/my-vault");
    expect(sourcePathPlaceholder("docx", docker)).toBe("/sources/my-specs");
    expect(sourcePathPlaceholder("obsidian", null)).toBe("/path/to/vault");
  });
});
