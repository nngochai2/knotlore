import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { searchNodes } from "@/api/graph";

/** Both search boxes use the same cache and never offer hits for an earlier term. */
export function useGraphSearch(text: string) {
  const term = text.trim();
  const [debounced, setDebounced] = useState(term);
  useEffect(() => {
    const timer = setTimeout(() => setDebounced(term), 200);
    return () => clearTimeout(timer);
  }, [term]);
  return useQuery({
    queryKey: ["graph-search", term],
    queryFn: () => searchNodes(term),
    enabled: term !== "" && term === debounced,
  });
}
