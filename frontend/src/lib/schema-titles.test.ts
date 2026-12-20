import { describe, expect, it } from "vitest";

import type { JsonSchema } from "./rule-rail";
import { withFieldTitles } from "./schema-titles";

const titleOf = (schema: JsonSchema, ...path: string[]) =>
  path.reduce((node, key) => node.properties![key]!, schema).title;

const object = (...keys: string[]): JsonSchema => ({
  type: "object",
  properties: Object.fromEntries(keys.map((k) => [k, { type: "string" }])),
});

/** Every property the three backend config schemas declare (rules/schema.py,
 * obsidian_schema.py, azure_devops/config.py). */
const BACKEND_PROPERTIES = `name node_label id_pattern id_flags id_format title_from category_signals
  named_extractions context id pattern flags group transform filter deduplicate sort include_paragraphs
  include_non_br_tables prose_extraction enabled target_entity_types target_relationship_types area_paths
  wiql_where auth pat_env username_env password_env scheme ca_bundle verify_tls fields description
  acceptance_criteria estimate requirement_id format code_roots prefixes diff_code_root diff_globs
  max_attachment_bytes include_folders tags_folder main_folder subfolder_type_map type_signals rel_keywords
  frontmatter type_key type_map property_keys`.split(/\s+/);

describe("withFieldTitles", () => {
  it("names the fields whose generated labels read badly", () => {
    const titled = withFieldTitles(object("wiql_where", "ca_bundle", "verify_tls", "rel_keywords"));
    expect(titleOf(titled, "wiql_where")).toBe("WIQL filter");
    expect(titleOf(titled, "ca_bundle")).toBe("CA bundle");
    expect(titleOf(titled, "verify_tls")).toBe("Verify TLS");
    expect(titleOf(titled, "rel_keywords")).toBe("Relationship keywords");
  });

  it("has a title for every property of every config schema", () => {
    const titled = withFieldTitles(object(...BACKEND_PROPERTIES));
    for (const key of BACKEND_PROPERTIES) {
      expect(titleOf(titled, key), key).toBeTruthy();
      expect(titleOf(titled, key), key).not.toContain("_");
    }
  });

  it("reaches nested objects, list items and either-or branches", () => {
    const titled = withFieldTitles({
      type: "object",
      properties: {
        code_roots: { type: "array", items: object("prefixes") },
        auth: { oneOf: [object("pat_env"), object("username_env")] },
        context: { type: "object", properties: { prose_extraction: object("target_entity_types") } },
      },
    });
    expect(titled.properties!.code_roots!.items!.properties!.prefixes!.title).toBe("Path prefixes");
    const branches = titled.properties!.auth!.oneOf as JsonSchema[];
    expect(titleOf(branches[1]!, "username_env")).toBe("Username environment variable");
    expect(titleOf(titled, "context", "prose_extraction", "target_entity_types")).toBe("Target entity types");
  });

  it("names the either-or branches, which the form would otherwise number", () => {
    const titled = withFieldTitles({
      type: "object",
      properties: { auth: { oneOf: [object("pat_env"), object("username_env", "password_env")] } },
    });
    const branches = titled.properties!.auth!.oneOf as JsonSchema[];
    expect(branches.map((b) => b.title)).toEqual(["Access token", "Username and password"]);
  });

  it("keeps a title the backend sends", () => {
    const titled = withFieldTitles({ type: "object", properties: { ca_bundle: { title: "Trusted CA file" } } });
    expect(titleOf(titled, "ca_bundle")).toBe("Trusted CA file");
  });

  it("leaves the schema it was given alone, constraints and all", () => {
    const schema: JsonSchema = { type: "object", required: ["ca_bundle"], properties: { ca_bundle: { type: "string" } } };
    const titled = withFieldTitles(schema);
    expect(schema.properties!.ca_bundle).toEqual({ type: "string" });
    expect(titled.required).toEqual(["ca_bundle"]);
    expect(titled.properties!.ca_bundle).toEqual({ type: "string", title: "CA bundle" });
  });
});
