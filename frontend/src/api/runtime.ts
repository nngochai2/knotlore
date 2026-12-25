/** Where the backend runs (#139), so path hints don't guess. */
import { api, unwrap, type Schemas } from "@/api/http";

export type DockerRuntime = Schemas["DockerOut"];

export function getRuntime() {
  return unwrap(api.GET("/api/runtime"));
}

/** It never changes while the backend runs. */
export const runtimeQuery = { queryKey: ["runtime"], queryFn: getRuntime, staleTime: Infinity } as const;
