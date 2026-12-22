/** The config schemas, as the Rules page's forms validate them (#11).
 *
 * The backend's schemas declare JSON Schema draft 2020-12 but use only
 * keywords draft-07 shares (type, properties, required, items, enum,
 * minLength, minimum, minItems, pattern, oneOf, additionalProperties), so
 * the forms validate them with react-jsonschema-form's default ajv
 * validator once the `$schema` declaration is dropped. The backend still
 * validates on save and preview. */
import validator from "@rjsf/validator-ajv8";
import type { RJSFSchema } from "@rjsf/utils";

import type { ConfigData, ErrorLocation, JsonSchema } from "@/lib/rule-rail";

export function formSchema(schema: JsonSchema): JsonSchema {
  const { $schema: _draft, ...rest } = schema;
  return rest;
}

export type ConfigError = ErrorLocation & { message: string };

/** Every way `data` fails `schema`, located for `entryKeysWithErrors`. */
export function configErrors(schema: JsonSchema, data: ConfigData): ConfigError[] {
  const { errors } = validator.rawValidation(formSchema(schema) as RJSFSchema, data);
  return (errors ?? []).map((error) => {
    const missing = error.keyword === "required" ? (error.params as { missingProperty?: string }).missingProperty : undefined;
    return {
      path: error.instancePath,
      message: error.message ?? error.keyword,
      ...(missing !== undefined ? { missingProperty: missing } : {}),
    };
  });
}

/** What the form reports after a row is removed, with each list that must
 * have an item (`minItems`) but now has none put back to not set: the state
 * a form opens in (#86), rather than an empty list that fails the schema and
 * blocks Save until the page is reloaded (#89). A setting that held nothing
 * else goes too. A list the config requires stays, so Save still says why. */
export function dropEmptyLists(schema: JsonSchema, data: ConfigData): ConfigData {
  const required = new Set(schema.required ?? []);
  const next: ConfigData = { ...data };
  for (const [key, property] of Object.entries(schema.properties ?? {})) {
    const value = next[key];
    if (property.type === "array" && Number(property.minItems ?? 0) > 0) {
      if (Array.isArray(value) && value.length === 0 && !required.has(key)) delete next[key];
    } else if (property.type === "object" && value !== null && typeof value === "object" && !Array.isArray(value)) {
      const pruned = dropEmptyLists(property, value as ConfigData);
      const emptied = Object.keys(pruned).length === 0 && Object.keys(value).length > 0;
      if (emptied && !required.has(key)) delete next[key];
      else next[key] = pruned;
    }
  }
  return next;
}
