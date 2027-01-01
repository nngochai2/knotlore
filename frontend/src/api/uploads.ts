/** Uploading, removing and restoring the files of an upload source (#212). */
import { api, unwrap, type Schemas } from "@/api/http";
import { createUploads, UploadError, type Sender } from "@/lib/uploads";

export type UploadState = Schemas["UploadStateOut"];
export type RemovedFile = Schemas["RemovedFileOut"];

/** The server takes changes to files only with it: another website can't send
 * it without a preflight, which is never answered. */
export const APP_HEADER = { "X-Knotlore-Request": "web" };

const byId = (instanceId: string) => ({ params: { path: { instance_id: instanceId } } });
const byFile = (instanceId: string, fileId: string) => ({ instance_id: instanceId, file_id: fileId });

export function getUploadLimits() {
  return unwrap(api.GET("/api/uploads/limits"));
}

export function getUploadState(instanceId: string) {
  return unwrap(api.GET("/api/instances/{instance_id}/uploads", byId(instanceId)));
}

export function listRemovedFiles(instanceId: string) {
  return unwrap(api.GET("/api/instances/{instance_id}/files/removed", byId(instanceId)));
}

export function removeFile(instanceId: string, fileId: string) {
  return unwrap(
    api.DELETE("/api/instances/{instance_id}/files/{file_id}", {
      params: { path: byFile(instanceId, fileId) },
      headers: APP_HEADER,
    }),
  );
}

export function restoreFile(instanceId: string, fileId: string, replace: boolean) {
  return unwrap(
    api.POST("/api/instances/{instance_id}/files/{file_id}/restore", {
      params: { path: byFile(instanceId, fileId), query: { replace } },
      headers: APP_HEADER,
    }),
  );
}

/** What the server said, or that it was never reached. */
function failure(request: XMLHttpRequest): UploadError {
  let detail: unknown;
  try {
    detail = (JSON.parse(request.responseText) as { detail?: unknown }).detail;
  } catch {
    detail = undefined;
  }
  return new UploadError(
    request.status,
    typeof detail === "string" ? detail : `The upload failed (${request.statusText || request.status}). Try again.`,
  );
}

/** `XMLHttpRequest`, since `fetch` can't say how much of a body has been sent. */
export const sendFile: Sender = (file, { instanceId, replace, onSent, signal }) =>
  new Promise((resolve, reject) => {
    const request = new XMLHttpRequest();
    const query = new URLSearchParams({ name: file.name, replace: String(replace) });
    request.open("PUT", `/api/instances/${encodeURIComponent(instanceId)}/files?${query}`);
    for (const [name, value] of Object.entries(APP_HEADER)) request.setRequestHeader(name, value);
    request.setRequestHeader("Content-Type", "application/octet-stream");
    request.upload.onprogress = (event) => onSent(event.loaded);
    request.upload.onload = () => onSent(file.size);
    request.onload = () => (request.status >= 200 && request.status < 300 ? resolve() : reject(failure(request)));
    request.onerror = () =>
      reject(new UploadError(0, "The upload didn't finish. Check the connection and try again."));
    request.onabort = () => reject(new UploadError(0, "Stopped."));
    signal.addEventListener("abort", () => request.abort());
    request.send(file);
  });

/** The one set of uploads in the window, whichever page is open. */
export const uploads = createUploads(sendFile);

if (typeof window !== "undefined") {
  window.addEventListener("beforeunload", (event) => {
    if (uploads.busy()) event.preventDefault();
  });
}
