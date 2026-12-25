/** Configs API (spec §7/§8): list for Ingest; get, update, samples and
 * preview for the Rules page (#11). */
import { api, apiErrorMessage, errorDetail, unwrap, type Schemas } from "@/api/http";
import { plural } from "@/lib/utils";

export type ConfigSummary = Schemas["ConfigSummaryOut"];
export type ConfigDetail = Schemas["ConfigDetailOut"];
export type Samples = Schemas["SamplesOut"];
/** A config's contents: its parsed YAML. */
export type ConfigData = ConfigDetail["data"];

export function listConfigs() {
  return unwrap(api.GET("/api/configs"));
}

export function getConfig(configId: string) {
  return unwrap(api.GET("/api/configs/{config_id}", { params: { path: { config_id: configId } } }));
}

/** Which environment variables the saved config names are set on the
 * server: names and yes/no, never values (#144). */
export function getCredentialStatus(configId: string) {
  return unwrap(api.GET("/api/configs/{config_id}/credentials", { params: { path: { config_id: configId } } }));
}

export function updateConfig(configId: string, data: ConfigData) {
  return unwrap(api.PUT("/api/configs/{config_id}", { params: { path: { config_id: configId } }, body: { data } }));
}

export function listSamples(configId: string) {
  return unwrap(api.GET("/api/configs/{config_id}/samples", { params: { path: { config_id: configId } } }));
}

/** A fixture id from `listSamples`, or a one-off uploaded file. */
export type Sample = { fixtureId: string } | { file: File };

/** Previews `data`, the page's unsaved config, against a sample; nothing
 * is written. */
export function previewConfig(configId: string, sample: Sample, data: ConfigData) {
  const form = new FormData();
  if ("fixtureId" in sample) form.append("fixture_id", sample.fixtureId);
  else form.append("sample", sample.file);
  form.append("data", JSON.stringify(data));

  return unwrap(
    api.POST("/api/configs/{config_id}/preview", {
      params: { path: { config_id: configId } },
      body: {},
      bodySerializer: () => form,
    }),
  );
}

export type SchemaError = { path: string; message: string };

/** The `{errors: [{path, message}]}` list a 422 carries for a config that
 * fails validation (the Configs API and preview share it), or `null` for
 * any other error. */
export function schemaErrors(error: unknown): SchemaError[] | null {
  const errors = (errorDetail(error, 422) as { errors?: unknown } | null | undefined)?.errors;
  return Array.isArray(errors) ? (errors as SchemaError[]) : null;
}

/** A toast-ready message for a failed save or preview: the first schema
 * error and how many there are, or the request's own error. */
export function configErrorMessage(error: unknown): string {
  const invalid = schemaErrors(error);
  if (!invalid || invalid.length === 0) return apiErrorMessage(error);
  return `The config has ${plural(invalid.length, "error")}: ${invalid[0]!.message}`;
}
