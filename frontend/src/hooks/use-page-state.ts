/** `useState` that survives the page's unmount (#141, ADR-0045): the value
 * lives in the page-state store under `key`, so leaving the page and coming
 * back restores it, and a reload starts fresh. */
import { useCallback, useLayoutEffect, useRef, useSyncExternalStore, type SetStateAction } from "react";

import { applyUpdate, pageState, recordScroll, restoredScroll, type PageStateStore } from "@/lib/page-state";

export function usePageState<T>(
  key: string,
  initial: T | (() => T),
  {
    keep,
    store = pageState,
  }: {
    /** Checked once when the page mounts (or `key` changes): a stored value
     * that fails it is dropped for `initial`, for state that only holds while
     * the server data it was made from does. */
    keep?: (value: T) => boolean;
    store?: PageStateStore;
  } = {},
): [T, (action: SetStateAction<T>) => void] {
  const checked = useRef<string | null>(null);
  if (checked.current !== key) {
    checked.current = key;
    if (keep && store.has(key) && !keep(store.get<T>(key) as T)) store.delete(key);
  }
  if (!store.has(key)) store.init(key, typeof initial === "function" ? (initial as () => T)() : initial);

  const read = useCallback(() => store.get<T>(key) as T, [store, key]);
  const value = useSyncExternalStore(store.subscribe, read, read);
  // Writes go to the store, not to this component, so an update that lands
  // after the page unmounted (a mutation finishing, say) is still there when
  // the user comes back.
  const set = useCallback(
    (action: SetStateAction<T>) => store.set(key, applyUpdate(action, store.get<T>(key) as T)),
    [store, key],
  );
  return [value, set];
}

/** Restores the window's scroll position for `key` once `ready` (the page's
 * content has rendered), and records it while the page is shown. */
export function useRestoredScroll(scope: string, ready: boolean, store: PageStateStore = pageState) {
  const restored = useRef<string | null>(null);
  useLayoutEffect(() => {
    if (!ready || restored.current === scope) return;
    restored.current = scope;
    const y = restoredScroll(store, scope);
    if (y !== undefined) window.scrollTo(0, y);
  }, [ready, scope, store]);
  useLayoutEffect(() => {
    if (!ready) return;
    const record = () => recordScroll(store, scope, window.scrollY);
    window.addEventListener("scroll", record, { passive: true });
    return () => window.removeEventListener("scroll", record);
  }, [ready, scope, store]);
}

/** `useRef` that survives the page's unmount: one mutable box per `key`,
 * kept in the page-state store. Changing it re-renders nothing. */
export function usePageRef<T>(key: string, initial: T): { current: T } {
  return usePageState(key, () => ({ current: initial }))[0];
}
