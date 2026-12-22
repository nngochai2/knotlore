/** One rail entry's form, generated from its slice of the config's JSON
 * Schema by react-jsonschema-form (#11, ADR-0042). Errors show inline as
 * the user types; a rule's `id` is read-only (ADR-0005). Only what the user
 * does reaches `onChange`: opening a form leaves the config as it was (#86). */
import { useEffect, useMemo, useRef } from "react";
import Form from "@rjsf/core";
import validator from "@rjsf/validator-ajv8";
import type { RJSFSchema, UiSchema } from "@rjsf/utils";

import type { ConfigData, RailEntry } from "@/lib/rule-rail";
import { dropEmptyLists, formSchema } from "@/lib/form-schema";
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
  // While it is being constructed, the form reports its data with the schema's
  // defaults filled in. It shows them either way; they aren't an edit. Nothing
  // the user does can arrive before the first effect.
  const mounted = useRef(false);
  useEffect(() => {
    mounted.current = true;
  }, []);
  // A single setting's field would repeat the panel's own heading (#78). Its
  // label stays for screen readers; a checkbox's is what you click, so stays.
  const repeatedTitle = useMemo(() => {
    const properties = Object.entries((entry.schema.properties ?? {}) as Record<string, { type?: string }>);
    const [only] = properties;
    return !entry.rule && properties.length === 1 && only && only[1].type !== "boolean" ? only[0] : null;
  }, [entry]);
  const uiSchema = useMemo<UiSchema>(
    () => ({
      "ui:submitButtonOptions": { norender: true },
      ...(repeatedTitle ? { [repeatedTitle]: { "ui:classNames": "repeats-title" } } : {}),
      ...Object.fromEntries(
        entry.readOnlyFields.map((field) => [
          field,
          { "ui:readonly": true, "ui:help": "Generated when the rule was created; renaming never changes it." },
        ]),
      ),
    }),
    [entry.readOnlyFields, repeatedTitle],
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
      // A list with a minimum length starts empty, not with blank rows.
      experimental_defaultFormStateBehavior={{ arrayMinItems: { populate: "never" } }}
      formData={entry.read(data)}
      liveValidate
      showErrorList={false}
      noHtml5Validate
      onChange={(event) => {
        if (!mounted.current) return;
        // Removing a list's last row leaves "not set", as on open (#89).
        onChange(entry.write(data, dropEmptyLists(entry.schema, (event.formData ?? {}) as ConfigData)));
      }}
    />
  );
}
