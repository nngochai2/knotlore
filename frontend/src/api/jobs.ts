/** Jobs API (spec §8). Polling only — no SSE (see `pages/Ingest.tsx`). */
import { api, unwrap, type Schemas } from "@/api/http";

export type Job = Schemas["JobOut"];
export type JobStatus = Job["status"];
export type DocStatus = Schemas["DocStatusOut"];
export type DocOutcome = DocStatus["outcome"];
export type OrphanFlag = Schemas["OrphanFlagOut"];
export type JobListResponse = Schemas["JobListResponse"];

const byId = (jobId: string) => ({ params: { path: { job_id: jobId } } });

type CreateJobRequest = Schemas["CreateJobRequest"];

/** `allow_empty_source` defaults to false on the server (#139), and the
 * generated type makes a defaulted field required, so it's optional here. */
export function createJob({
  allow_empty_source = false,
  ...payload
}: Omit<CreateJobRequest, "allow_empty_source"> & Partial<Pick<CreateJobRequest, "allow_empty_source">>) {
  return unwrap(api.POST("/api/jobs", { body: { ...payload, allow_empty_source } }));
}

export function getJob(jobId: string) {
  return unwrap(api.GET("/api/jobs/{job_id}", byId(jobId)));
}

export function listJobs(params: { instanceId?: string; limit?: number; offset?: number } = {}) {
  return unwrap(
    api.GET("/api/jobs", {
      params: { query: { instance_id: params.instanceId, limit: params.limit, offset: params.offset } },
    }),
  );
}

export function cancelJob(jobId: string) {
  return unwrap(api.POST("/api/jobs/{job_id}/cancel", byId(jobId)));
}
