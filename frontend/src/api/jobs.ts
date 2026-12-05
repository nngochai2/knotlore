/** Jobs API (spec §8). Polling only — no SSE (see `pages/Ingest.tsx`). */
import { api, unwrap, type Schemas } from "@/api/http";

export type Job = Schemas["JobOut"];
export type JobStatus = Job["status"];
export type DocStatus = Schemas["DocStatusOut"];
export type DocOutcome = DocStatus["outcome"];
export type OrphanFlag = Schemas["OrphanFlagOut"];
export type JobListResponse = Schemas["JobListResponse"];

const byId = (jobId: string) => ({ params: { path: { job_id: jobId } } });

export function createJob(payload: Schemas["CreateJobRequest"]) {
  return unwrap(api.POST("/api/jobs", { body: payload }));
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
