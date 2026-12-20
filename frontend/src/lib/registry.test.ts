import { describe, expect, it } from "vitest";

import { displaySourcePath, sourceLabel } from "./registry";

describe("sourceLabel", () => {
  it("calls the docx source by the Landing page's name", () => {
    expect(sourceLabel("docx")).toBe("Spec documents");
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
