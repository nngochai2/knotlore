import { describe, expect, it } from "vitest";

import { configErrors, dropEmptyLists, formSchema } from "@/lib/form-schema";

const schema = {
  $schema: "https://json-schema.org/draft/2020-12/schema",
  type: "object",
  required: ["name"],
  properties: { name: { type: "string", minLength: 1 }, rules: { type: "array", items: { type: "string" } } },
  additionalProperties: false,
};

describe("formSchema", () => {
  it("drops the draft declaration and keeps everything else", () => {
    const { $schema: _dropped, ...rest } = schema;
    expect(formSchema(schema)).toEqual(rest);
  });
});

describe("configErrors", () => {
  it("is empty for a valid config", () => {
    expect(configErrors(schema, { name: "x", rules: ["a"] })).toEqual([]);
  });

  it("locates each error by JSON pointer, with the missing property for required", () => {
    const errors = configErrors(schema, { rules: [1] });

    expect(errors).toEqual(
      expect.arrayContaining([
        expect.objectContaining({ path: "", missingProperty: "name" }),
        expect.objectContaining({ path: "/rules/0" }),
      ]),
    );
    expect(errors.every((e) => typeof e.message === "string")).toBe(true);
  });
});

describe("dropEmptyLists (#89)", () => {
  const list = { type: "array", items: { type: "string", minLength: 1 }, minItems: 1 };
  const azure = {
    type: "object",
    required: ["name"],
    properties: {
      name: { type: "string" },
      diff_globs: { type: "array", items: { type: "string" } },
      codes: list,
      fields: { type: "object", properties: { description: list, estimate: list } },
    },
  };

  it("takes a list that must have an item back to not set once its last row is removed", () => {
    expect(dropEmptyLists(azure, { name: "x", codes: [] })).toEqual({ name: "x" });
  });

  it("does the same for a list inside a setting, and for the setting it empties", () => {
    expect(dropEmptyLists(azure, { name: "x", fields: { description: [] } })).toEqual({ name: "x" });
  });

  it("keeps what else is in that setting", () => {
    expect(dropEmptyLists(azure, { name: "x", fields: { description: [], estimate: ["a"] } })).toEqual({
      name: "x",
      fields: { estimate: ["a"] },
    });
  });

  it("leaves a list that has rows, or may be empty, as it is", () => {
    const data = { name: "x", codes: ["a"], diff_globs: [] };

    expect(dropEmptyLists(azure, data)).toEqual(data);
  });

  it("leaves a setting the user left empty on purpose", () => {
    expect(dropEmptyLists(azure, { name: "x", fields: {} })).toEqual({ name: "x", fields: {} });
  });

  it("keeps an empty list the config requires, so Save still says why it can't", () => {
    const required = { ...azure, required: ["codes"] };

    expect(dropEmptyLists(required, { codes: [] })).toEqual({ codes: [] });
  });
});

describe("a value typed where an environment variable name belongs (#144)", () => {
  const MESSAGE = "Enter the name of an environment variable (letters, digits and _), not the username itself.";
  const envName = { type: "string", pattern: "^[A-Za-z_][A-Za-z0-9_]*$", "x-pattern-message": MESSAGE };
  const adoSchema = {
    type: "object",
    properties: {
      name: { type: "string", pattern: "^[a-z]+$" },
      auth: {
        oneOf: [
          { type: "object", required: ["pat_env"], additionalProperties: false, properties: { pat_env: envName } },
          {
            type: "object",
            required: ["username_env", "password_env"],
            additionalProperties: false,
            properties: { username_env: envName, password_env: envName },
          },
        ],
      },
    },
  };

  it("says it must be a variable name, in the schema's own words, not the regex", () => {
    const errors = configErrors(adoSchema, { auth: { username_env: "DOMAIN\\jane", password_env: "ADO_PASSWORD" } });

    expect(errors.map((e) => e.message)).toContain(MESSAGE);
    expect(errors.some((e) => e.message.includes("must match pattern"))).toBe(false);
  });

  it("drops the oneOf noise that comes with it", () => {
    const errors = configErrors(adoSchema, { auth: { username_env: "DOMAIN\\jane", password_env: "ADO_PASSWORD" } });

    expect(errors.map((e) => e.message)).toEqual([MESSAGE]);
    expect(errors[0]!.path).toBe("/auth/username_env");
  });

  it("accepts a real variable name", () => {
    expect(configErrors(adoSchema, { auth: { username_env: "ADO_USERNAME", password_env: "ADO_PASSWORD" } })).toEqual([]);
  });

  it("leaves a pattern without a message alone", () => {
    const errors = configErrors(adoSchema, { name: "NOPE" });

    expect(errors[0]!.message).toMatch(/pattern/);
  });
});
