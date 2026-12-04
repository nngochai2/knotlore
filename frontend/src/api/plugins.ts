/** Plugins API (spec §8, ADR-0031, ADR-0039). Hand-written until #34
 * replaces every `api/*.ts` module with the generated OpenAPI client. */
import { request } from "@/api/http";

export type PluginTier = "core" | "maintained" | "example";
export type PluginKind = "local" | "unmanaged" | "external";
export type PluginStatus =
  | "stopped"
  | "starting"
  | "running"
  | "unhealthy"
  | "crashed"
  | "port_in_use"
  | "reachable"
  | "unreachable";

export interface Plugin {
  id: string;
  label: string;
  description: string;
  /** null: a third-party (external) server */
  tier: PluginTier | null;
  kind: PluginKind;
  status: PluginStatus;
  /** local plugins only: started when the backend boots */
  enabled: boolean | null;
  /** local and unmanaged: the port assistants connect to */
  port: number | null;
  mcp_path: string | null;
  /** external: the MCP URL; unmanaged: where the backend reaches it */
  url: string | null;
  exit_code: number | null;
  log_tail: string[];
  missing_credentials: string[];
}

export interface PluginCredential {
  key: string;
  label: string;
  secret: boolean;
  required: boolean;
  placeholder: string;
  is_set: boolean;
  /** never returned for a secret */
  value: string | null;
}

export interface PluginDetail extends Plugin {
  credentials: PluginCredential[];
}

export interface ManifestError {
  path: string;
  message: string;
}

export interface PluginList {
  plugins: Plugin[];
  errors: ManifestError[];
  /** the address local plugins bind to (KNOTLORE_BIND) */
  bind: string;
}

export interface RegisterPluginRequest {
  id: string;
  label: string;
  url: string;
  description?: string;
  health_url?: string;
}

export function listPlugins() {
  return request<PluginList>("/plugins");
}

export function getPlugin(id: string) {
  return request<PluginDetail>(`/plugins/${encodeURIComponent(id)}`);
}

export function registerPlugin(payload: RegisterPluginRequest) {
  return request<PluginDetail>("/plugins", { method: "POST", body: JSON.stringify(payload) });
}

export function unregisterPlugin(id: string) {
  return request<void>(`/plugins/${encodeURIComponent(id)}`, { method: "DELETE" });
}

export function startPlugin(id: string) {
  return request<PluginDetail>(`/plugins/${encodeURIComponent(id)}/start`, { method: "POST" });
}

export function stopPlugin(id: string) {
  return request<PluginDetail>(`/plugins/${encodeURIComponent(id)}/stop`, { method: "POST" });
}

export function putPluginCredentials(id: string, fields: Record<string, string>) {
  return request<PluginDetail>(`/plugins/${encodeURIComponent(id)}/credentials`, {
    method: "PUT",
    body: JSON.stringify({ fields }),
  });
}
