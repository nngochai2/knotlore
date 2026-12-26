import { createElement } from "react";
import { renderToString } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

import { RuleForm } from "@/components/rule-form";
import { settingEntry, settingsOf, type ConfigData, type JsonSchema } from "@/lib/config-settings";

/** The settings of the Azure DevOps config schema that have something to
 * fill in unasked: a default, or a list with a minimum length (#86). */
const list: JsonSchema = { type: "array", items: { type: "string", minLength: 1 }, minItems: 1 };
const schema: JsonSchema = {
  type: "object",
  properties: {
    verify_tls: { type: "boolean", default: true },
    diff_globs: { type: "array", items: { type: "string" }, default: ["*.diff"] },
    fields: { type: "object", properties: { description: list, acceptance_criteria: list, estimate: list } },
  },
};

/** Opens one setting's form on a config that doesn't set it, as the Rules
 * page does: `renderToString` mounts nothing, so this is the first render. */
function open(setting: string, config: ConfigData = {}) {
  const entry = settingEntry(settingsOf(schema).find((s) => s.key === setting)!);
  const onChange = vi.fn();
  const html = renderToString(createElement(RuleForm, { entry, data: config, onChange }));
  return { html, onChange };
}

describe("RuleForm, opening a setting the config doesn't have", () => {
  it.each(["verify_tls", "diff_globs", "fields"])("leaves the config alone (%s)", (setting) => {
    expect(open(setting).onChange).not.toHaveBeenCalled();
  });

  it("still shows the value that applies by default", () => {
    expect(open("verify_tls").html).toContain('checked=""');
    expect(open("diff_globs").html).toContain('value="*.diff"');
  });

  it("invents no empty list rows, which would be invalid before anything was typed", () => {
    const { html } = open("fields");
    expect(html).not.toContain("<input");
    expect(html).not.toContain("text-danger");
  });
});
