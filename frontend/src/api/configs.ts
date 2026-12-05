/** Configs API (spec §7/§8): just the list read Ingest needs. The Rules
 * page (#11) will add the rest (get/create/update/preview). */
import { api, unwrap, type Schemas } from "@/api/http";

export type ConfigSummary = Schemas["ConfigSummaryOut"];

export function listConfigs() {
  return unwrap(api.GET("/api/configs"));
}
