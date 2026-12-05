/** Plugins API (spec §8, ADR-0031, ADR-0039). */
import { api, unwrap, type Schemas } from "@/api/http";

export type Plugin = Schemas["PluginOut"];
export type PluginTier = NonNullable<Plugin["tier"]>;
export type PluginKind = Plugin["kind"];
export type PluginStatus = Plugin["status"];
export type PluginCredential = Schemas["CredentialOut"];
export type PluginDetail = Schemas["PluginDetailOut"];
export type ManifestError = Schemas["ManifestErrorOut"];
export type PluginList = Schemas["PluginListOut"];
export type RegisterPluginRequest = Schemas["RegisterPluginRequest"];

const byId = (id: string) => ({ params: { path: { plugin_id: id } } });

export function listPlugins() {
  return unwrap(api.GET("/api/plugins"));
}

export function getPlugin(id: string) {
  return unwrap(api.GET("/api/plugins/{plugin_id}", byId(id)));
}

export function registerPlugin(payload: RegisterPluginRequest) {
  return unwrap(api.POST("/api/plugins", { body: payload }));
}

export function unregisterPlugin(id: string) {
  return unwrap(api.DELETE("/api/plugins/{plugin_id}", byId(id)));
}

export function startPlugin(id: string) {
  return unwrap(api.POST("/api/plugins/{plugin_id}/start", byId(id)));
}

export function stopPlugin(id: string) {
  return unwrap(api.POST("/api/plugins/{plugin_id}/stop", byId(id)));
}

export function putPluginCredentials(id: string, fields: Record<string, string>) {
  return unwrap(api.PUT("/api/plugins/{plugin_id}/credentials", { ...byId(id), body: { fields } }));
}
