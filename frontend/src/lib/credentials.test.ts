import { describe, expect, it } from "vitest";

import { credentialNote } from "@/lib/credentials";

const vars = [
  { field: "username_env", name: "ADO_USERNAME", is_set: true },
  { field: "password_env", name: "ADO_PASSWORD", is_set: false },
];

describe("credentialNote", () => {
  it("says a set variable is set", () => {
    expect(credentialNote(vars, "username_env", "ADO_USERNAME")).toEqual({ tone: "ok", text: "ADO_USERNAME is set on the server." });
  });

  it("says how to fix an unset one", () => {
    const note = credentialNote(vars, "password_env", "ADO_PASSWORD");

    expect(note?.tone).toBe("warn");
    expect(note?.text).toContain("ADO_PASSWORD is not set");
    expect(note?.text).toContain(".env");
  });

  it("asks to save when the name was edited, as only saved names are checked", () => {
    expect(credentialNote(vars, "username_env", "OTHER_NAME", "ADO_USERNAME")).toEqual({
      tone: "info",
      text: "Save to check whether OTHER_NAME is set.",
    });
  });

  it("says nothing before the status loads or for an empty field", () => {
    expect(credentialNote(undefined, "username_env", "ADO_USERNAME")).toBeNull();
    expect(credentialNote(vars, "username_env", "")).toBeNull();
    expect(credentialNote(vars, "username_env", undefined)).toBeNull();
  });
});
