/** Client UI state that outlives a page's unmount (#141, ADR-0045).
 *
 * React Router unmounts a page when the user moves to another tab, and its
 * `useState` goes with it. A page keeps what the user chose or typed here
 * instead, under keys scoped by page (and by Instance or config where the
 * state belongs to one). The store is plain memory in this module, so it
 * lasts until the page is reloaded and is never written to `sessionStorage`
 * or `localStorage`. Server data stays in TanStack Query (ADR-0015). */

type Listener = () => void;

export type PageStateStore = {
  has(key: string): boolean;
  get<T>(key: string): T | undefined;
  /** Stores a value and tells subscribers. */
  set(key: string, value: unknown): void;
  /** Stores a value without telling subscribers, for a first render's
   * initial value: nothing has rendered from it yet. */
  init(key: string, value: unknown): void;
  delete(key: string): void;
  subscribe(listener: Listener): () => void;
  /** Ties a scope's keys (`<scope>.*`) to one origin, for example the history
   * entry a link opened: a different origin drops them, so the scope starts
   * fresh. Returns whether they were dropped. */
  claim(scope: string, origin: string): boolean;
};

export function createPageStateStore(): PageStateStore {
  const values = new Map<string, unknown>();
  const listeners = new Set<Listener>();
  const notify = () => listeners.forEach((listener) => listener());
  const originKey = (scope: string) => `${scope}#origin`;

  return {
    has: (key) => values.has(key),
    get: <T>(key: string) => values.get(key) as T | undefined,
    set(key, value) {
      if (values.get(key) === value && values.has(key)) return;
      values.set(key, value);
      notify();
    },
    init(key, value) {
      values.set(key, value);
    },
    delete(key) {
      if (values.delete(key)) notify();
    },
    subscribe(listener) {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    claim(scope, origin) {
      if (values.get(originKey(scope)) === origin) return false;
      for (const key of [...values.keys()]) if (key.startsWith(`${scope}.`)) values.delete(key);
      values.set(originKey(scope), origin);
      return true;
    },
  };
}

/** The app's one store. A reload re-runs this module, so it starts empty. */
export const pageState = createPageStateStore();

/** The value a functional update produces, as `useState`'s setter does. */
export function applyUpdate<T>(action: T | ((previous: T) => T), previous: T): T {
  return typeof action === "function" ? (action as (previous: T) => T)(previous) : action;
}

/** A page's recorded scroll position, under `<scope>.scroll`. */
export function recordScroll(store: PageStateStore, scope: string, y: number) {
  store.init(`${scope}.scroll`, y);
}

export function restoredScroll(store: PageStateStore, scope: string): number | undefined {
  return store.get<number>(`${scope}.scroll`);
}
