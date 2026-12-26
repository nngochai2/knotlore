import { useEffect, useState } from "react";

/** `value`, once it has stopped changing for `delay` ms: a path being typed
 * is previewed when the user pauses, not on every keystroke. */
export function useDebouncedValue<T>(value: T, delay: number): T {
  const [settled, setSettled] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setSettled(value), delay);
    return () => clearTimeout(timer);
  }, [value, delay]);
  return settled;
}
