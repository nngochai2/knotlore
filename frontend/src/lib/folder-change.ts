/** Pointing an instance at its moved folder (#125), from the instance page. */
import { errorDetail } from "@/api/http";
import { duplicateInstanceId } from "@/api/instances";

/** Mirrors the backend's FOLDER_SOURCES (app/pipeline/registry.py). A tracker
 * project's URL is part of its ids, so it can't be changed. */
export function hasFolderPath(sourceType: string): boolean {
  return sourceType === "docx" || sourceType === "obsidian";
}

/** The path to save, or null if there is nothing to change. */
export function newFolderPath(typed: string, current: string): string | null {
  const path = typed.trim();
  return path === "" || path === current ? null : path;
}

export interface FolderChangeProblem {
  message: string;
  /** The instance already on that folder, to link to. */
  existingInstanceId: string | null;
}

/** Why the server refused a new folder, when it's something to act on in the
 * dialog, so it stays there (ADR-0016). Null for any other failure. */
export function folderChangeProblem(error: unknown): FolderChangeProblem | null {
  const conflict = errorDetail(error, 409);
  if (typeof conflict === "string") {
    return {
      message: "A job is running for this instance. Change the folder once it has finished.",
      existingInstanceId: null,
    };
  }
  if (conflict) {
    return {
      message: "Another instance already uses that folder with the same destination.",
      existingInstanceId: duplicateInstanceId(error),
    };
  }
  const rejected = errorDetail(error, 422);
  return typeof rejected === "string" ? { message: rejected, existingInstanceId: null } : null;
}
