/** The typed API client every `api/*.ts` domain module uses (ADR-0033,
 * #34). Its types are generated from the backend's OpenAPI schema
 * (`openapi.json` → `schema.d.ts`, via `npm run gen:api`); never edit
 * `schema.d.ts` by hand. CI regenerates both and fails if they're stale.
 *
 * The schema's paths already carry the `/api` prefix (ADR-0040); in dev the
 * Vite proxy forwards `/api` to the backend unchanged. */
import createClient from "openapi-fetch";

import type { components, paths } from "@/api/schema";

export type Schemas = components["schemas"];

export const api = createClient<paths>();

export class ApiError extends Error {
  status: number;
  detail: unknown;

  constructor(status: number, detail: unknown) {
    super(typeof detail === "string" ? detail : JSON.stringify(detail));
    this.status = status;
    this.detail = detail;
  }
}

/** A readable message for any error a request threw: FastAPI's `detail`
 * when there is one, otherwise the error's own message. */
export function apiErrorMessage(error: unknown): string {
  if (error instanceof ApiError && typeof error.detail === "object" && error.detail && "detail" in error.detail) {
    const detail = (error.detail as { detail: unknown }).detail;
    return typeof detail === "string" ? detail : JSON.stringify(detail);
  }
  return error instanceof Error ? error.message : String(error);
}

/** FastAPI's `detail` from an `ApiError` with this status, or `undefined`
 * for any other error. Callers narrow the shape they expect. */
export function errorDetail(error: unknown, status: number): unknown {
  if (!(error instanceof ApiError) || error.status !== status) return undefined;
  return (error.detail as { detail?: unknown } | null)?.detail;
}

/** The response body of a successful call, or a thrown `ApiError` carrying
 * FastAPI's error body, so TanStack Query sees failures as errors. */
export async function unwrap<T>(
  call: Promise<{ data?: T; error?: unknown; response: Response }>,
): Promise<T> {
  const { data, error, response } = await call;
  if (!response.ok) {
    // An empty error body arrives as ""; fall back to the status text.
    throw new ApiError(response.status, error || response.statusText);
  }
  return data as T;
}
