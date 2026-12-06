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
