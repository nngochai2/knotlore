import { describe, expect, it } from "vitest";

import { claudeAddCommand, connectionNote, mcpJsonSnippet } from "@/lib/plugin-display";

const URL = "http://127.0.0.1:8104/mcp";
const AUTH = { Authorization: "Basic <base64(user:api_token)>" };

describe("claudeAddCommand", () => {
  it("has no header options for a plugin that declares none", () => {
    expect(claudeAddCommand("jenkins", URL, {})).toBe(`claude mcp add --transport http jenkins ${URL}`);
  });

  it("passes each header the user has to fill in", () => {
    expect(claudeAddCommand("jenkins", URL, { ...AUTH, "X-Project": "<project>" })).toBe(
      `claude mcp add --transport http jenkins ${URL}` +
        ` --header "Authorization: Basic <base64(user:api_token)>" --header "X-Project: <project>"`,
    );
  });

  it("keeps a value with shell characters as one literal argument", () => {
    expect(claudeAddCommand("x", URL, { "X-Note": 'say "<word>" for $5' })).toContain(
      String.raw`--header "X-Note: say \"<word>\" for \$5"`,
    );
  });
});

describe("mcpJsonSnippet", () => {
  it("has no headers key for a plugin that declares none", () => {
    expect(JSON.parse(mcpJsonSnippet("jenkins", URL, {}))).toEqual({
      mcpServers: { jenkins: { type: "http", url: URL } },
    });
  });

  it("carries the headers, placeholders and all", () => {
    expect(JSON.parse(mcpJsonSnippet("jenkins", URL, AUTH))).toEqual({
      mcpServers: { jenkins: { type: "http", url: URL, headers: AUTH } },
    });
  });
});

describe("connectionNote", () => {
  it("says there is no authentication when a plugin asks for no header", () => {
    expect(connectionNote({})).toBe("Streamable HTTP, no authentication: use it only on a trusted network.");
  });

  it("asks the user to fill in the placeholders when it does", () => {
    expect(connectionNote(AUTH)).toBe(
      "Streamable HTTP: replace each <placeholder> with your own value, which Knotlore never sees or stores. " +
        "Use it only on a trusted network.",
    );
  });
});
