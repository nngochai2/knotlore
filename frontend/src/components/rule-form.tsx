/** One rail entry's form, generated from its slice of the config's JSON
 * Schema by react-jsonschema-form (#11, ADR-0042). Errors show inline as
 * the user types; a rule's `id` is read-only (ADR-0005). */
import { useMemo } from "react";
import Form from "@rjsf/core";
import validator from "@rjsf/validator-ajv8";
import type { RJSFSchema, UiSchema } from "@rjsf/utils";

import type { ConfigData, RailEntry } from "@/lib/rule-rail";
import { formSchema } from "@/lib/form-schema";
import "./rule-form.css";

export function RuleForm({
  entry,
  data,
  onChange,
}: {
  entry: RailEntry;
  data: ConfigData;
  onChange: (data: ConfigData) => void;
}) {
  const schema = useMemo(() => formSchema(entry.schema) as RJSFSchema, [entry.schema]);
  const uiSchema = useMemo<UiSchema>(
    () => ({
      "ui:submitButtonOptions": { norender: true },
      ...Object.fromEntries(
        entry.readOnlyFields.map((field) => [
          field,
          { "ui:readonly": true, "ui:help": "Generated when the rule was created; renaming never changes it." },
        ]),
      ),
    }),
    [entry.readOnlyFields],
  );

  return (
    <Form
      className="rjsf"
      // RJSF's default prefix gives the form's fieldset id="root", which
      // collides with the app's mount point (and its #root styles).
      idPrefix="rule"
      schema={schema}
      uiSchema={uiSchema}
      validator={validator}
      formData={entry.read(data)}
      liveValidate
      showErrorList={false}
      noHtml5Validate
      onChange={(event) => onChange(entry.write(data, (event.formData ?? {}) as ConfigData))}
    />
  );
}
