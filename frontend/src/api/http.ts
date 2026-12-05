/** Thin fetch wrapper over the FastAPI backend (spec §8), shared by every
 * `api/*.ts` domain module. The backend serves its API under `/api`
 * (ADR-0040); in dev the Vite proxy forwards `/api` to it unchanged. */

const BASE_URL = "/api";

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

export async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${BASE_URL}${path}`, {
    ...init,
    headers: { "Content-Type": "application/json", ...init?.headers },
  });
  if (!res.ok) {
    const detail = await res.json().catch(() => res.statusText);
    throw new ApiError(res.status, detail);
  }
  if (res.status === 204) return undefined as T;
  return res.json() as Promise<T>;
}
