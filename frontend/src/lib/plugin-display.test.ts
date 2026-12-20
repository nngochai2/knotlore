import { describe, expect, it } from "vitest";

import { pluginDescription } from "./plugin-display";

describe("pluginDescription", () => {
  it("drops decision-record numbers", () => {
    expect(pluginDescription("Which files they changed (ADR-0038).")).toEqual({
      summary: "Which files they changed.",
      details: "",
    });
  });

  it("keeps the first sentence up front and the rest as details", () => {
    const text =
      "Issues and pull/merge requests on GitLab or GitHub. Read-only unless GIT_ALLOW_WRITES is true. " +
      "Anyone who can reach this server acts as the token's owner (ADR-0041).";
    expect(pluginDescription(text)).toEqual({
      summary: "Issues and pull/merge requests on GitLab or GitHub.",
      details:
        "Read-only unless GIT_ALLOW_WRITES is true. Anyone who can reach this server acts as the token's owner.",
    });
  });

  it("doesn't split on the dots inside file names and versions", () => {
    const text = "Work items and attached .docx/.xlsx files from Oracle 12.1+ (sql/db_setup.sql), in one place.";
    expect(pluginDescription(text)).toEqual({ summary: text, details: "" });
  });
});
