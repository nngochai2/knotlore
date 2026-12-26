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

import { offerChoices, type ConfigData, type ErrorLocation, type JsonSchema } from "@/lib/config-settings";

export function formSchema(schema: JsonSchema): JsonSchema {
  const { $schema: _draft, ...rest } = schema;
  return rest;
}

export type ConfigError = ErrorLocation & { message: string };

type RawError = { keyword?: string; name?: string; schemaPath?: string; message?: string };

/** The schema's own message for a failed `pattern` (`x-pattern-message`),
 * found by following the error's `schemaPath`. It lets a field say what the
 * value should be, without showing the regex (#144). */
function patternMessage(schema: JsonSchema, schemaPath: string | undefined): string | undefined {
  if (!schemaPath) return undefined;
  let node: unknown = schema;
  for (const segment of schemaPath.replace(/^#\//, "").split("/").slice(0, -1)) {
    node = (node as Record<string, unknown> | undefined)?.[segment];
  }
  const message = (node as Record<string, unknown> | undefined)?.["x-pattern-message"];
  return typeof message === "string" ? message : undefined;
}

/** Errors as the user should read them: a failed pattern says what the
 * schema says, and the `oneOf` / `additionalProperties` errors that a branch
 * mismatch adds alongside are dropped when a pattern error already explains
 * it. Works on ajv's errors and RJSF's (`name` is its keyword). */
export function improveErrors<T extends RawError>(schema: JsonSchema, errors: T[]): T[] {
  const keyword = (e: RawError) => e.keyword ?? e.name;
  const branch = (e: RawError) => /^(.*\/oneOf\/\d+)\//.exec(e.schemaPath ?? "")?.[1];
  const explained = errors.filter((e) => keyword(e) === "pattern" && patternMessage(schema, e.schemaPath) !== undefined);
  // The branch the user is filling in is the one a pattern error is in; what
  // the other branches say about it is noise.
  const branches = new Set(explained.map(branch));
  return errors
    .filter((e) => explained.length === 0 || (keyword(e) !== "oneOf" && (branch(e) === undefined || branches.has(branch(e)))))
    .map((e) => {
      const message = keyword(e) === "pattern" ? patternMessage(schema, e.schemaPath) : undefined;
      return message === undefined ? e : { ...e, message };
    });
}

/** Every way `data` fails `schema`, located for `entryKeysWithErrors`. */
export function configErrors(schema: JsonSchema, data: ConfigData): ConfigError[] {
  // With the types the editors offer, which saving checks too.
  const { errors } = validator.rawValidation(offerChoices(formSchema(schema)) as RJSFSchema, data);
  return improveErrors(schema, errors ?? []).map((error) => {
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
