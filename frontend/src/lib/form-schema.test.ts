import { describe, expect, it } from "vitest";

import { configErrors, formSchema } from "@/lib/form-schema";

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
