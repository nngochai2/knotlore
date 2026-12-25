import { describe, expect, it } from "vitest";
import { QueryClient, QueryObserver } from "@tanstack/react-query";

import { jobQueryOptions, type Job } from "@/api/jobs";

const job = (status: Job["status"]) => ({ id: "job-1", status }) as Job;

/** Resolves once `observer` holds a job with `status`. */
function settles(
  observer: { subscribe: (listener: (result: { data?: Job }) => void) => () => void },
  status: Job["status"],
) {
  return new Promise<void>((resolve) => {
    const unsubscribe = observer.subscribe((result) => {
      if (result.data?.status === status) {
        unsubscribe();
        resolve();
      }
    });
  });
}

describe("jobQueryOptions (#141)", () => {
  it("fetches the job again when the user comes back, so a job that finished meanwhile shows its final status", async () => {
    const client = new QueryClient();
    let server: Job["status"] = "running";
    const options = jobQueryOptions("job-1", async () => job(server));

    // On the Ingest page, watching the job run.
    const watching = new QueryObserver(client, options);
    await settles(watching, "running");

    // Away on another page: nothing observes the job, and it finishes.
    server = "completed";

    // Back on the Ingest page: the cache still says running, but not as a
    // fresh answer, and a fetch follows straight away.
    const back = new QueryObserver(client, options);
    expect(back.getCurrentResult().data?.status).toBe("running");
    expect(back.getCurrentResult().isFetchedAfterMount).toBe(false);
    await settles(back, "completed");
    expect(back.getCurrentResult().isFetchedAfterMount).toBe(true);
    client.clear();
  });

  it("stops polling once the job reaches a final status", () => {
    const { refetchInterval } = jobQueryOptions("job-1", async () => job("completed"));
    const at = (status: Job["status"]) => refetchInterval({ state: { data: job(status) } });
    expect(at("running")).toBe(1000);
    expect(at("completed")).toBe(false);
    expect(at("failed")).toBe(false);
    expect(at("cancelled")).toBe(false);
  });
});
