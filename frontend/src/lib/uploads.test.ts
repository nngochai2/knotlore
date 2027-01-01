/** Sending a batch of Word files (#212). */
import { describe, expect, it, vi } from "vitest";

import { createUploads, sortPicked, summary, throttled, UploadError, type Sender } from "@/lib/uploads";

const limits = { max_file_bytes: 100, max_files: 5 };
const file = (name: string, size = 10) => ({ name, size }) as File;
const names = (files: File[]) => files.map((f) => f.name);

describe("what is picked", () => {
  it("refuses what isn't a .docx or is too big, before sending, naming each", () => {
    const sorted = sortPicked([file("a.docx"), file("notes.pdf"), file("~$a.docx"), file("big.docx", 101), file("B.DOCX")], limits, []);

    expect(names(sorted.send)).toEqual(["a.docx", "B.DOCX"]);
    expect(sorted.refused.map((r) => [r.name, r.reason])).toEqual([
      ["notes.pdf", "Not a .docx file."],
      ["~$a.docx", "Word's lock file for an open document, not the document."],
      ["big.docx", "Larger than 100 bytes."],
    ]);
  });

  it("finds the names already in use, whatever their case or accents", () => {
    const sorted = sortPicked([file("ĐẶC TẢ.docx".normalize("NFD")), file("new.docx")], limits, ["đặc tả.docx"]);

    expect(names(sorted.send)).toEqual(["new.docx"]);
    expect(sorted.clashing.map((c) => c.existing)).toEqual(["đặc tả.docx"]);
  });

  it("takes one of two picked files with the same name", () => {
    const sorted = sortPicked([file("a.docx"), file("A.docx")], limits, []);

    expect(names(sorted.send)).toEqual(["a.docx"]);
    expect(sorted.refused).toEqual([{ name: "A.docx", size: 10, reason: "Picked twice." }]);
  });

  it("takes none when there are more than the limit", () => {
    const six = Array.from({ length: 6 }, (_, i) => file(`${i}.docx`));

    expect(sortPicked(six, limits, [])).toEqual({ send: [], clashing: [], refused: [], tooMany: 6 });
  });
});

/** A sender the test answers by hand. */
function held() {
  const calls: { name: string; replace: boolean; done: () => void; fail: (status: number) => void; sent: (n: number) => void }[] = [];
  const send: Sender = (file, { replace, onSent }) =>
    new Promise((resolve, reject) => {
      calls.push({
        name: file.name,
        replace,
        sent: onSent,
        done: () => resolve(),
        fail: (status) => reject(new UploadError(status, `failed ${status}`)),
      });
    });
  return { calls, send };
}

const settle = () => new Promise((resolve) => setTimeout(resolve, 0));

describe("a batch", () => {
  it("sends a few at a time and reports each file", async () => {
    const { calls, send } = held();
    const uploads = createUploads(send, { atOnce: 2, wait: async () => {} });
    uploads.add("s", [{ file: file("a.docx"), replace: false }, { file: file("b.docx"), replace: true }, { file: file("c.docx"), replace: false }]);

    expect(calls.map((c) => [c.name, c.replace])).toEqual([["a.docx", false], ["b.docx", true]]);
    calls[0].sent(4);
    expect(uploads.items("s").map((i) => [i.state, i.sent])).toEqual([["arriving", 4], ["arriving", 0], ["queued", 0]]);
    calls[0].sent(10);
    expect(uploads.items("s")[0].state).toBe("checking");

    calls[0].done();
    calls[1].fail(422);
    await settle();

    expect(uploads.items("s").map((i) => [i.state, i.message])).toEqual([
      ["saved", undefined],
      ["failed", "failed 422"],
      ["arriving", undefined],
    ]);
    expect(uploads.busy()).toBe(true);
    calls[2].done();
    await settle();
    expect(uploads.busy()).toBe(false);
  });

  it("tries again quietly while the server is busy with other uploads", async () => {
    const { calls, send } = held();
    const uploads = createUploads(send, { atOnce: 1, wait: async () => {} });
    uploads.add("s", [{ file: file("a.docx"), replace: false }]);

    calls[0].fail(503);
    await settle();

    expect(calls).toHaveLength(2);
    expect(uploads.items("s")[0].state).toBe("arriving");
  });

  it("keeps what was refused before sending, and starts afresh once finished", async () => {
    const { calls, send } = held();
    const uploads = createUploads(send, { atOnce: 1, wait: async () => {} });
    uploads.add("s", [{ file: file("a.docx"), replace: false }], [{ name: "x.pdf", size: 3, reason: "Not a .docx file." }]);
    calls[0].done();
    await settle();

    expect(summary(uploads.items("s"))).toMatchObject({ saved: 1, total: 1, problems: [{ name: "x.pdf" }] });

    uploads.add("s", [{ file: file("b.docx"), replace: false }]);

    expect(uploads.items("s").map((i) => i.name)).toEqual(["b.docx"]);
  });

  it("puts failures before refusals and skips, and measures progress by bytes", async () => {
    const { calls, send } = held();
    const uploads = createUploads(send, { atOnce: 2, wait: async () => {} });
    uploads.add(
      "s",
      [{ file: file("a.docx", 30), replace: false }, { file: file("b.docx", 70), replace: false }],
      [{ name: "x.pdf", size: 3, reason: "Not a .docx file." }],
      ["old.docx"],
    );
    calls[1].sent(20);

    expect(summary(uploads.items("s")).fraction).toBeCloseTo(0.2);
    calls[0].fail(422);
    await settle();
    expect(summary(uploads.items("s")).problems.map((p) => [p.name, p.state])).toEqual([
      ["a.docx", "failed"],
      ["x.pdf", "refused"],
      ["old.docx", "skipped"],
    ]);
  });
});

it("says that a dropped folder can't be, rather than that it is no .docx", () => {
  const sorted = sortPicked([file("a.docx")], limits, [], ["Specs"]);

  expect(sorted.refused).toEqual([
    { name: "Specs", size: 0, reason: "Folders can't be dropped. Open it and pick the files inside." },
  ]);
});

describe("trying again", () => {
  it("hands back what failed on the way, not what the server refused for what it is", async () => {
    const { calls, send } = held();
    const uploads = createUploads(send, { atOnce: 9, wait: async () => {} });
    const statuses = [0, 408, 500, 507, 422, 413, 409];
    uploads.add("s", statuses.map((status) => ({ file: file(`${status}.docx`), replace: status === 500 })));
    statuses.forEach((status, i) => calls[i].fail(status));
    await settle();

    // To be sorted again, so a replace is asked about again.
    const again = uploads.retryable("s");

    expect(again.map((a) => a.file.name)).toEqual(["0.docx", "408.docx", "500.docx", "507.docx"]);
    uploads.drop("s", again.map((a) => a.id));
    expect(uploads.items("s").map((i) => i.name)).toEqual(["422.docx", "413.docx", "409.docx"]);
  });

  it("is still offered after more files are picked, unless the file is among them", async () => {
    const { calls, send } = held();
    const uploads = createUploads(send, { atOnce: 9, wait: async () => {} });
    uploads.add("s", [{ file: file("a.docx"), replace: false }, { file: file("b.docx"), replace: false }]);
    calls[0].fail(0);
    calls[1].fail(0);
    await settle();

    uploads.add("s", [{ file: file("B.docx"), replace: false }]);

    expect(uploads.retryable("s").map((a) => a.file.name)).toEqual(["a.docx"]);
    expect(uploads.items("s").map((i) => i.name)).toEqual(["a.docx", "B.docx"]);
  });
});

it("doesn't send a name again while it is on its way", () => {
  const sorted = sortPicked([file("A.docx")], limits, [], [], ["a.docx"]);

  expect(sorted.send).toEqual([]);
  expect(sorted.refused).toEqual([{ name: "A.docx", size: 10, reason: "Already being uploaded." }]);
});

describe("refreshing while many files are saved", () => {
  it("happens once in a while, and once more after the last", () => {
    vi.useFakeTimers();
    const run = vi.fn();
    const refresh = throttled(run, 1500);

    for (let i = 0; i < 200; i++) refresh();
    expect(run).toHaveBeenCalledTimes(1);
    vi.advanceTimersByTime(1500);
    expect(run).toHaveBeenCalledTimes(2);
    vi.advanceTimersByTime(5000);
    expect(run).toHaveBeenCalledTimes(2);
    refresh();
    expect(run).toHaveBeenCalledTimes(3);
    vi.useRealTimers();
  });
});
