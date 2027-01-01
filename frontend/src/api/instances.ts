/** Instances API (spec §8, ADR-0025/0026). */
import { api, errorDetail, unwrap, type Schemas } from "@/api/http";
import { APP_HEADER } from "@/api/uploads";

export type Instance = Schemas["InstanceOut"];
export type CreateInstanceRequest = Schemas["CreateInstanceRequest"];

const byId = (instanceId: string) => ({ params: { path: { instance_id: instanceId } } });

export function listInstances() {
  return unwrap(api.GET("/api/instances"));
}

export function getInstance(instanceId: string) {
  return unwrap(api.GET("/api/instances/{instance_id}", byId(instanceId)));
}

export type SourceDocument = Schemas["DocumentOut"];
export type DocumentFilter = "all" | "problems" | "unread";

export const DOCUMENT_PAGE = 50;

/** A page of a source's documents, matched by name and state (#211). */
export function listDocuments(instanceId: string, query: { q: string; state: DocumentFilter; offset: number }) {
  return unwrap(
    api.GET("/api/instances/{instance_id}/documents", {
      params: { ...byId(instanceId).params, query: { ...query, limit: DOCUMENT_PAGE } },
    }),
  );
}

export function createInstance(payload: CreateInstanceRequest) {
  // The header is what lets an upload source be made (#212).
  return unwrap(api.POST("/api/instances", { body: payload, headers: APP_HEADER }));
}

/** The id of the instance that already owns this source and sinks, from a
 * duplicate-instance 409's `{message, existing_instance_id}` detail (#75),
 * or `null` for any other error. */
export function duplicateInstanceId(error: unknown): string | null {
  const id = (errorDetail(error, 409) as { existing_instance_id?: unknown } | null | undefined)?.existing_instance_id;
  return typeof id === "string" ? id : null;
}

/** What the server says became of a removed source (#213), or null for any
 * other error, such as an address that never was a source. */
export function goneMessage(error: unknown): string | null {
  const detail = errorDetail(error, 404) as { gone?: unknown; message?: unknown } | string | null | undefined;
  return typeof detail === "object" && detail?.gone === true ? String(detail.message) : null;
}

export function renameInstance(instanceId: string, name: string) {
  return unwrap(api.PATCH("/api/instances/{instance_id}", { ...byId(instanceId), body: { name } }));
}

/** Follows a folder that was moved or renamed (#125). Folder sources only. */
export function changeSourcePath(instanceId: string, sourcePath: string) {
  return unwrap(api.PATCH("/api/instances/{instance_id}", { ...byId(instanceId), body: { source_path: sourcePath } }));
}

export function deleteInstance(instanceId: string) {
  // The header is what lets an upload source's files be moved (#212).
  return unwrap(api.DELETE("/api/instances/{instance_id}", { ...byId(instanceId), headers: APP_HEADER }));
}
