/** Sending a batch of Word files to an upload source (#212).
 *
 * A batch lives outside the page, so leaving it and coming back finds the
 * uploads still going; closing the window warns while they are. */
export type UploadLimits = { max_file_bytes: number; max_files: number };

export class UploadError extends Error {
  status: number;

  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

export type Sender = (
  file: File,
  options: { instanceId: string; replace: boolean; onSent: (bytes: number) => void },
) => Promise<void>;

export type Refused = { name: string; size: number; reason: string };
export type Clash = { file: File; existing: string };

export type UploadState = "queued" | "arriving" | "checking" | "saved" | "failed" | "refused" | "skipped";

export type UploadItem = {
  id: number;
  name: string;
  size: number;
  sent: number;
  state: UploadState;
  message?: string;
  /** It failed on the way, not for what it is. */
  retryable?: boolean;
};

/** A dropped connection, a stalled body or a server in trouble. */
function worthRetrying(error: unknown): boolean {
  return error instanceof UploadError && (error.status === 0 || error.status === 408 || error.status >= 500);
}

/** `run` now, then at most once every `ms`, the last call never lost. */
export function throttled(run: () => void, ms: number): () => void {
  let waiting = false;
  let again = false;
  const call = () => {
    if (waiting) {
      again = true;
      return;
    }
    waiting = true;
    run();
    setTimeout(() => {
      waiting = false;
      if (again) {
        again = false;
        call();
      }
    }, ms);
  };
  return call;
}

/** Two names the server would take for one file. */
export function nameKey(name: string): string {
  return name.normalize("NFC").toLowerCase();
}

export function sizeText(bytes: number): string {
  if (bytes >= 1024 * 1024) return `${Math.round(bytes / (1024 * 1024))} MB`;
  if (bytes >= 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${bytes} bytes`;
}

/** What to send, what to ask about and what to refuse, before anything is sent.
 * The server checks it all again. */
export function sortPicked(files: File[], limits: UploadLimits, existing: string[], folders: string[] = []) {
  const send: File[] = [];
  const clashing: Clash[] = [];
  const refused: Refused[] = [];
  if (files.length > limits.max_files) return { send, clashing, refused, tooMany: files.length };
  for (const name of folders) {
    refused.push({ name, size: 0, reason: "Folders can't be dropped. Open it and pick the files inside." });
  }
  const inUse = new Map(existing.map((name) => [nameKey(name), name]));
  const picked = new Set<string>();
  for (const file of files) {
    const refuse = (reason: string) => refused.push({ name: file.name, size: file.size, reason });
    const key = nameKey(file.name);
    if (!key.endsWith(".docx")) refuse("Not a .docx file.");
    else if (file.name.startsWith("~$")) refuse("Word's lock file for an open document, not the document.");
    else if (file.size > limits.max_file_bytes) refuse(`Larger than ${sizeText(limits.max_file_bytes)}.`);
    else if (picked.has(key)) refuse("Picked twice.");
    else {
      picked.add(key);
      const current = inUse.get(key);
      if (current === undefined) send.push(file);
      else clashing.push({ file, existing: current });
    }
  }
  return { send, clashing, refused, tooMany: 0 };
}

const PROBLEM_ORDER: Partial<Record<UploadState, number>> = { failed: 0, refused: 1, skipped: 2 };

/** One batch as the page shows it: one progress, and the problems first. */
export function summary(items: UploadItem[]) {
  const sending = items.filter((i) => i.state !== "refused" && i.state !== "skipped");
  const bytes = sending.reduce((sum, i) => sum + i.size, 0);
  const done = sending.reduce((sum, i) => sum + (i.state === "saved" || i.state === "failed" ? i.size : i.sent), 0);
  const count = (state: UploadState) => sending.filter((i) => i.state === state).length;
  return {
    total: sending.length,
    saved: count("saved"),
    failed: count("failed"),
    retryable: sending.filter((i) => i.retryable).length,
    arriving: count("arriving"),
    checking: count("checking"),
    finished: sending.every((i) => i.state === "saved" || i.state === "failed"),
    fraction: bytes === 0 ? 1 : done / bytes,
    problems: items
      .filter((i) => PROBLEM_ORDER[i.state] !== undefined)
      .sort((a, b) => PROBLEM_ORDER[a.state]! - PROBLEM_ORDER[b.state]!),
  };
}

/** How long a 503 is retried: the server takes only so many uploads at once. */
const BUSY_TRIES = 120;

export function createUploads(
  send: Sender,
  { atOnce = 3, wait = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms)) } = {},
) {
  const batches = new Map<string, UploadItem[]>();
  const queue: { instanceId: string; id: number; file: File; replace: boolean }[] = [];
  const listeners = new Set<() => void>();
  /** What a retryable failure was sending, by item. */
  const failed = new Map<number, (typeof queue)[number]>();
  const empty: UploadItem[] = [];
  let running = 0;
  let nextId = 0;

  const busy = () => running > 0 || queue.length > 0;
  const items = (instanceId: string) => batches.get(instanceId) ?? empty;
  const changed = () => listeners.forEach((listener) => listener());

  function update(instanceId: string, id: number, change: Partial<UploadItem>) {
    // A new array each time, for React to see.
    batches.set(instanceId, items(instanceId).map((i) => (i.id === id ? { ...i, ...change } : i)));
    changed();
  }

  async function sendOne(job: (typeof queue)[number]) {
    const { instanceId, id, file, replace } = job;
    update(instanceId, id, { state: "arriving", sent: 0 });
    for (let tries = 1; ; tries++) {
      try {
        await send(file, {
          instanceId,
          replace,
          onSent: (sent) => update(instanceId, id, { sent, state: sent >= file.size ? "checking" : "arriving" }),
        });
        update(instanceId, id, { state: "saved", sent: file.size });
        return;
      } catch (error) {
        if (error instanceof UploadError && error.status === 503 && tries < BUSY_TRIES) {
          await wait(Math.min(500 * tries, 5000));
          update(instanceId, id, { state: "arriving", sent: 0 });
          continue;
        }
        const retryable = worthRetrying(error);
        if (retryable) failed.set(id, job);
        const message = error instanceof Error ? error.message : String(error);
        update(instanceId, id, { state: "failed", message, retryable });
        return;
      }
    }
  }

  function pump() {
    while (running < atOnce && queue.length > 0) {
      running++;
      void sendOne(queue.shift()!).finally(() => {
        running--;
        pump();
        changed();
      });
    }
  }

  return {
    items,
    busy,
    subscribe(listener: () => void) {
      listeners.add(listener);
      return () => void listeners.delete(listener);
    },
    /** Adds to the source's batch, or starts a new one if that is finished. */
    add(instanceId: string, files: { file: File; replace: boolean }[], refused: Refused[] = [], skipped: string[] = []) {
      const kept = summary(items(instanceId)).finished ? [] : items(instanceId);
      const added: UploadItem[] = files.map(({ file }) => ({
        id: nextId++,
        name: file.name,
        size: file.size,
        sent: 0,
        state: "queued",
      }));
      queue.push(...files.map(({ file, replace }, i) => ({ instanceId, id: added[i].id, file, replace })));
      batches.set(instanceId, [
        ...kept,
        ...added,
        ...refused.map((r) => ({ id: nextId++, name: r.name, size: r.size, sent: 0, state: "refused" as const, message: r.reason })),
        ...skipped.map((name) => ({ id: nextId++, name, size: 0, sent: 0, state: "skipped" as const, message: "Already in this source, so not sent." })),
      ]);
      changed();
      pump();
    },
    retry(instanceId: string) {
      for (const item of items(instanceId)) {
        const job = item.retryable ? failed.get(item.id) : undefined;
        if (!job) continue;
        failed.delete(item.id);
        queue.push(job);
        update(instanceId, item.id, { state: "queued", sent: 0, message: undefined, retryable: false });
      }
      pump();
    },
    /** Puts a finished batch's report away. */
    clear(instanceId: string) {
      for (const item of items(instanceId)) failed.delete(item.id);
      batches.delete(instanceId);
      changed();
    },
  };
}

export type Uploads = ReturnType<typeof createUploads>;
