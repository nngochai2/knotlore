/** Configs API (spec §7/§8): list, templates, create and folder preview for
 * Ingest (#152); get, update, samples and preview for the Rules page (#11);
 * suggestions from a folder and their preview (#153). */
import { api, apiErrorMessage, errorDetail, unwrap, type Schemas } from "@/api/http";
import { plural } from "@/lib/utils";

export type ConfigSummary = Schemas["ConfigSummaryOut"];
export type ConfigDetail = Schemas["ConfigDetailOut"];
export type Samples = Schemas["SamplesOut"];
/** A config's contents: its parsed YAML. */
export type ConfigData = ConfigDetail["data"];
export type ConfigSuggestion = Schemas["SuggestOut"];
export type Suggestion = Schemas["SuggestionOut"];
export type Finding = Schemas["FindingOut"];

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

/** A source type's default rules, to save as a new config (#152). */
export function getConfigTemplate(sourceType: string) {
  return unwrap(
    api.GET("/api/config-templates/{source_type}", { params: { path: { source_type: sourceType } } }),
  );
}

export function createConfig(body: Schemas["CreateConfigRequest"]) {
  return unwrap(api.POST("/api/configs", { body }));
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

/** Previews the saved config against the documents in the user's folder
 * (#152): `document` (relative to the folder), or the first one there.
 * Nothing is written. */
export function previewFolder(configId: string, sourcePath: string, document: string | null) {
  const form = new FormData();
  form.append("source_path", sourcePath);
  if (document !== null) form.append("document", document);

  return unwrap(
    api.POST("/api/configs/{config_id}/preview", {
      params: { path: { config_id: configId } },
      body: {},
      bodySerializer: () => form,
    }),
  );
}

/** A draft config for the user's folder, with the evidence for each guess
 * (#153). Read-only: nothing is saved until the draft is created. */
export function suggestConfig(sourceType: string, sourcePath: string) {
  return unwrap(api.POST("/api/configs/suggest", { body: { source_type: sourceType, source_path: sourcePath } }));
}

/** Previews an unsaved new config, such as a suggested draft, against the
 * user's folder: `document`, or the first one there. Nothing is written. */
export function previewNewConfig(sourceType: string, data: ConfigData, sourcePath: string, document: string | null) {
  const form = new FormData();
  form.append("source_type", sourceType);
  form.append("data", JSON.stringify(data));
  form.append("source_path", sourcePath);
  if (document !== null) form.append("document", document);

  return unwrap(api.POST("/api/configs/preview", { body: {} as never, bodySerializer: () => form }));
}

/** Why a folder couldn't be previewed: missing, empty or unreadable, as a
 * run would say it (#122, #139). `null` for any other error. */
export type FolderError = { code: "source_not_found" | "empty_source" | "source_unavailable"; message: string };

export function folderPreviewError(error: unknown): FolderError | null {
  const detail = errorDetail(error, 422) as { error_code?: unknown; message?: unknown } | null | undefined;
  if (typeof detail?.error_code !== "string" || typeof detail.message !== "string") return null;
  // An upload source's folder is named for what it holds, not where (#212).
  const message = detail.message.replace(/'[^']*[\\/]uploads[\\/][0-9a-f]{32}'/g, "this source's uploaded files");
  return { code: detail.error_code as FolderError["code"], message };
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
  // A folder that can't be read, or a pick that can't be made, says why itself.
  const told = errorDetail(error, 422) as { message?: unknown } | null | undefined;
  if (typeof told?.message === "string") return told.message;
  const invalid = schemaErrors(error);
  if (!invalid || invalid.length === 0) return apiErrorMessage(error);
  return `The config has ${plural(invalid.length, "error")}: ${invalid[0]!.message}`;
}

export type PickTable = Schemas["TableOut"];
export type Correction = Schemas["CorrectionOut"];
export type TableRequest = Schemas["TableRequest"];
export type CorrectRequest = Schemas["CorrectRequest"];

/** One table's cells and where the rules read from in it (#184). */
export function tableToPickFrom(body: TableRequest) {
  return unwrap(api.POST("/api/configs/correct/table", { body }));
}

/** The rules changed to take the picked cells, and what that changes in the
 * folder. Nothing is written. */
export function correctByExample(body: CorrectRequest) {
  return unwrap(api.POST("/api/configs/correct", { body }));
}

export type IdPattern = Schemas["IdPatternOut"];

/** ID settings for a layout from example IDs (#184). Reads nothing. */
export function idPatternFrom(data: ConfigData, layoutId: string, examples: string[]) {
  return unwrap(api.POST("/api/configs/id-pattern", { body: { data, layout_id: layoutId, examples } }));
}

/** Rejects if a run couldn't use a hand-typed pattern for the layout. */
export function checkPattern(data: ConfigData, layoutId: string, pattern: string) {
  return unwrap(api.POST("/api/configs/id-pattern/check", { body: { data, layout_id: layoutId, pattern } }));
}

