import { Box, Database, House, Plug, Plus, SlidersHorizontal, Waypoints, type LucideIcon } from "lucide-react";
import type { ConfigSummary } from "@/api/configs";
import type { Instance } from "@/api/instances";
import type { GraphNode } from "@/lib/graph-view";
import { sourceLabel } from "@/lib/registry";
import { entityTypeName } from "@/lib/type-names";

export function onDeviceThemeChange(sync: (dark: boolean) => void) {
  if (typeof globalThis.matchMedia !== "function") return () => {};
  const media = globalThis.matchMedia("(prefers-color-scheme: dark)");
  const update = () => sync(media.matches);
  media.addEventListener("change", update);
  return () => media.removeEventListener("change", update);
}

export const pages = [
  { name: "Home", to: "/", Icon: House },
  { name: "Graph", to: "/graph", Icon: Waypoints },
  { name: "Rules", to: "/rules", Icon: SlidersHorizontal },
  { name: "Sources", to: "/instances", Icon: Database },
  { name: "Plugins", to: "/plugins", Icon: Plug },
];

export type Command = {
  name: string;
  hint: string;
  Icon: LucideIcon;
  to: string;
  nodeId?: string;
};

export function workspaceCommands(
  term: string,
  instances: Pick<Instance, "id" | "name" | "source_type">[],
  configs: Pick<ConfigSummary, "id" | "title">[],
  nodes: Pick<GraphNode, "id" | "name" | "type">[],
): Command[] {
  const query = term.trim().toLowerCase();
  const commands: Command[] = [
    ...pages.map((page) => ({ ...page, hint: "Page" })),
    { name: "Add source", hint: "Action", Icon: Plus, to: "/ingest" },
    ...instances.map(({ id, name, source_type }) => ({
      name, hint: sourceLabel(source_type), Icon: Database, to: "/instances/" + encodeURIComponent(id),
    })),
    ...configs.map(({ id, title }) => ({
      name: title, hint: "Rules", Icon: SlidersHorizontal, to: "/rules/" + encodeURIComponent(id),
    })),
  ];
  const matches = commands.filter(({ name, hint, to }) =>
    [name, hint, to.split("/")[1]].some((label) => label.toLowerCase().includes(query)),
  );
  // Graph search also matches identifiers that needn't occur in a node's name.
  for (const { id, name, type } of nodes) {
    matches.push({ name, hint: type ? entityTypeName(type) : "Node", Icon: Box, to: "/graph", nodeId: id });
  }
  function rank({ name }: Command) {
    const label = name.toLowerCase();
    return label === query ? 0 : label.startsWith(query) ? 1 : label.includes(query) ? 2 : 3;
  }
  return matches.sort((a, b) => rank(a) - rank(b));
}

export type ShortcutKey = Pick<
  KeyboardEvent,
  "key" | "ctrlKey" | "metaKey" | "shiftKey" | "altKey" | "repeat" | "isComposing" | "defaultPrevented"
>;

/** What a key press does to workspace search: Ctrl/Cmd K or `/`. In a field
 * `/` is text, while Ctrl/Cmd K still opens it. */
export function searchShortcut(
  event: ShortcutKey,
  { searchOpen, inField, overlayOpen }: { searchOpen: boolean; inField: boolean; overlayOpen: boolean },
): "open" | "close" | null {
  if (event.defaultPrevented || event.isComposing || event.altKey || event.repeat) return null;
  const modified = event.ctrlKey || event.metaKey;
  const toggle = modified && !event.shiftKey && event.key.toLowerCase() === "k";
  if (searchOpen) return toggle ? "close" : null;
  if (!toggle && (modified || event.key !== "/")) return null;
  return overlayOpen || (inField && !toggle) ? null : "open";
}
