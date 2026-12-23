import { describe, expect, it } from "vitest";

import { ApiError } from "@/api/http";
import { folderChangeProblem, hasFolderPath, newFolderPath } from "@/lib/folder-change";

describe("hasFolderPath", () => {
  it("is true for the sources that read a folder", () => {
    expect(hasFolderPath("docx")).toBe(true);
    expect(hasFolderPath("obsidian")).toBe(true);
  });

  it("is false for a tracker project, whose ids include its URL", () => {
    expect(hasFolderPath("azure_devops")).toBe(false);
  });
});

describe("newFolderPath", () => {
  it("is the typed path without surrounding spaces", () => {
    expect(newFolderPath("  /specs/2027 ", "/specs/2026")).toBe("/specs/2027");
  });

  it("is null when blank or unchanged", () => {
    expect(newFolderPath("   ", "/specs/2026")).toBeNull();
    expect(newFolderPath("/specs/2026 ", "/specs/2026")).toBeNull();
  });
});

describe("folderChangeProblem", () => {
  const refused = (status: number, detail: unknown) => folderChangeProblem(new ApiError(status, { detail }));

  it("names the instance that already has the folder", () => {
    expect(refused(409, { message: "An instance for '/a' already exists", existing_instance_id: "abc" })).toEqual({
      message: "Another instance already uses that folder with the same destination.",
      existingInstanceId: "abc",
    });
  });

  it("still reports the clash when the server can't say which instance", () => {
    expect(refused(409, { message: "An instance for '/a' already exists", existing_instance_id: null })).toEqual({
      message: "Another instance already uses that folder with the same destination.",
      existingInstanceId: null,
    });
  });

  it("says to wait while a job is running", () => {
    expect(refused(409, "A job is running for this instance")).toEqual({
      message: "A job is running for this instance. Change the folder once it has finished.",
      existingInstanceId: null,
    });
  });

  it("passes on why the server rejected the path", () => {
    expect(refused(422, "source_path can't be blank")).toEqual({
      message: "source_path can't be blank",
      existingInstanceId: null,
    });
  });

  it("is null for a failure the dialog can't resolve", () => {
    expect(refused(500, "boom")).toBeNull();
    expect(folderChangeProblem(new TypeError("Failed to fetch"))).toBeNull();
  });
});
