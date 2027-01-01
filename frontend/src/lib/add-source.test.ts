/** Add source with uploaded files (#213). */
import { describe, expect, it, vi } from "vitest";

import { isUnfinished, justReadNotice, removalNote, uploadSourceName, waitingFor } from "@/lib/add-source";
import { createUploads, type Sender } from "@/lib/uploads";

const file = (name: string) => ({ name, size: 10 }) as File;
const settle = () => new Promise((resolve) => setTimeout(resolve, 0));

describe("the name of an upload source nobody named", () => {
  it("is one no other source has", () => {
    expect(uploadSourceName(" Specs ", ["Specs"])).toBe("Specs");
    expect(uploadSourceName("", [])).toBe("Uploaded documents");
    expect(uploadSourceName("", ["Uploaded documents", "Uploaded documents (2)"])).toBe("Uploaded documents (3)");
  });
});

it("carries on only with an upload source that never ran", () => {
  expect(isUnfinished({ uploads: true, job_count: 0 })).toBe(true);
  expect(isUnfinished({ uploads: true, job_count: 1 })).toBe(false);
  expect(isUnfinished({ uploads: false, job_count: 0 })).toBe(false);
});

it("says the removal date in plain words, with the year when it isn't this one", () => {
  const now = new Date(2027, 0, 1);
  expect(removalNote(new Date(2027, 0, 31, 12).toISOString(), now)).toBe(
    "If you don't run it, this source is removed on 31 January.",
  );
  expect(removalNote(new Date(2028, 0, 2, 12).toISOString(), now)).toContain("2 January 2028");
});

describe("stopping uploads", () => {
  function hanging() {
    const signals: AbortSignal[] = [];
    const send: Sender = (_, { signal }) =>
      new Promise((_resolve, reject) => {
        signals.push(signal);
        signal.addEventListener("abort", () => reject(new Error("aborted")));
      });
    return { signals, send };
  }

  it("gives up on what is being sent and what is queued, and is then not busy", async () => {
    const { signals, send } = hanging();
    const uploads = createUploads(send, { atOnce: 1 });
    uploads.add("a", ["1.docx", "2.docx"].map((n) => ({ file: file(n), replace: false })));
    expect(waitingFor(uploads.items("a"))).toBe("Waiting for 2 files of 2.");

    uploads.stop("a");
    await settle();

    expect(signals.map((s) => s.aborted)).toEqual([true]);
    expect(uploads.items("a").map((i) => i.state)).toEqual(["skipped", "skipped"]);
    expect(uploads.busy()).toBe(false);
    expect(waitingFor(uploads.items("a"))).toBeNull();
  });

  it("leaves another source's files going", async () => {
    const send = vi.fn<Sender>(() => new Promise(() => {}));
    const uploads = createUploads(send);
    uploads.add("a", [{ file: file("1.docx"), replace: false }]);
    uploads.add("b", [{ file: file("2.docx"), replace: false }]);

    uploads.stop("a");

    expect(uploads.items("b")[0].state).toBe("arriving");
  });
});

describe("the notice after a run", () => {
  const job = (...unread: (boolean | null)[]) => ({
    status: "completed" as const,
    doc_statuses: unread.map((u, i) => ({
      doc_id: `${i}`,
      outcome: "updated" as const,
      error: null,
      warning: null,
      label: null,
      unread: u,
    })),
  });

  it("counts the documents just read that have something unread", () => {
    expect(justReadNotice(job(true, true, false, false, null))).toBe(
      "2 of the 5 documents just read have IDs these rules didn't read.",
    );
    expect(justReadNotice(job(true))).toBe("The document just read has IDs these rules didn't read.");
  });

  it("says nothing when none is known to have, or the run didn't complete", () => {
    expect(justReadNotice(job(false, null))).toBeNull();
    expect(justReadNotice({ ...job(true), status: "failed" })).toBeNull();
    expect(justReadNotice(undefined)).toBeNull();
  });
});
