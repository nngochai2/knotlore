import { describe, expect, it } from "vitest";

import fixture from "@/lib/config-schemas.fixture.json";
import { entityTypeName, relationshipTypeName } from "@/lib/type-names";

const { subfolder_type_map: types, rel_keywords: relationships } = fixture.obsidian.schema.properties;

describe("type names", () => {
  // The names the config schemas carry, which the Rules editor shows.
  it("names every entity type as the schemas do", () => {
    for (const [constant, name] of Object.entries(types.additionalProperties["x-value-text"])) {
      expect(entityTypeName(constant)).toBe(name);
    }
  });

  it("names every relationship type as the schemas do", () => {
    for (const [constant, name] of Object.entries(relationships.additionalProperties["x-value-text"])) {
      expect(relationshipTypeName(constant)).toBe(name);
    }
  });
});
