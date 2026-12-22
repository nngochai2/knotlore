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
