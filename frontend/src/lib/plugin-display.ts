import type { Plugin, PluginStatus, PluginTier } from "@/api/plugins";

/** Pill styling for a plugin's status. */
export const PLUGIN_STATUS_STYLES: Record<PluginStatus, string> = {
  running: "bg-[var(--ok-soft)] text-[var(--ok)]",
  reachable: "bg-[var(--ok-soft)] text-[var(--ok)]",
  starting: "bg-[var(--accent-soft)] text-[var(--accent-ink)]",
  stopped: "bg-[var(--surface-2)] text-[var(--ink-muted)]",
  unhealthy: "bg-[var(--warn-soft)] text-[var(--warn)]",
  port_in_use: "bg-[var(--warn-soft)] text-[var(--warn)]",
  crashed: "bg-[var(--fail-soft)] text-[var(--fail)]",
  unreachable: "bg-[var(--fail-soft)] text-[var(--fail)]",
};

export const PLUGIN_STATUS_LABELS: Record<PluginStatus, string> = {
  running: "running",
  reachable: "reachable",
  starting: "starting",
  stopped: "stopped",
  unhealthy: "unhealthy",
  port_in_use: "port in use",
  crashed: "crashed",
  unreachable: "unreachable",
};

/** ADR-0031/0035 tiers; external servers have none and show as third-party (ADR-0039). */
export const TIER_LABELS: Record<PluginTier | "third-party", string> = {
  core: "core",
  maintained: "maintained",
  example: "example",
  "third-party": "third-party",
};

export const TIER_HINTS: Record<PluginTier | "third-party", string> = {
  core: "Ships with Knotlore and is part of the quickstart.",
  maintained: "Maintained and tested by Knotlore.",
  example: "A reference implementation; fixes are best-effort.",
  "third-party": "Registered by URL; Knotlore doesn't run or support it.",
};

export const KIND_LABELS: Record<Plugin["kind"], string> = {
  local: "run by Knotlore",
  unmanaged: "run outside Knotlore",
  external: "external server",
};

const LOOPBACK = new Set(["127.0.0.1", "localhost", "::1", "[::1]"]);

export function isLoopback(host: string): boolean {
  return LOOPBACK.has(host);
}

/** The URL an AI assistant connects to. A local or unmanaged plugin is on
 * the same host the browser reached Knotlore on, at the plugin's own port
 * (ADR-0039); an external one is wherever it was registered. */
export function connectionUrl(plugin: Plugin, hostname: string = window.location.hostname): string | null {
  if (plugin.kind === "external") return plugin.url;
  if (plugin.port == null || plugin.mcp_path == null) return null;
  // Plugins bind 127.0.0.1 by default; "localhost" can resolve to ::1 first
  // in some clients, which would miss them.
  const host =
    hostname === "localhost"
      ? "127.0.0.1"
      : hostname.includes(":") && !hostname.startsWith("[")
        ? `[${hostname}]`
        : hostname;
  return `http://${host}:${plugin.port}${plugin.mcp_path}`;
}

/** The headers each user adds to their own client (manifest
 * `connect.headers`, #50). Their values hold <placeholders>: the snippets
 * pass them on as they are, and Knotlore never takes or stores the values. */
export type ConnectHeaders = Plugin["connect_headers"];

export function connectionNote(headers: ConnectHeaders): string {
  return Object.keys(headers).length === 0
    ? "Streamable HTTP, no authentication: use it only on a trusted network."
    : "Streamable HTTP: replace each <placeholder> with your own value, which Knotlore never sees or stores. " +
        "Use it only on a trusted network.";
}

export function mcpJsonSnippet(id: string, url: string, headers: ConnectHeaders): string {
  const server = { type: "http", url, ...(Object.keys(headers).length > 0 && { headers }) };
  return JSON.stringify({ mcpServers: { [id]: server } }, null, 2);
}

export function claudeAddCommand(id: string, url: string, headers: ConnectHeaders): string {
  const options = Object.entries(headers).map(
    // Escaped so a shell passes the header on exactly as written.
    ([name, value]) => ` --header "${name}: ${value.replace(/["\\$`]/g, "\\$&")}"`,
  );
  return `claude mcp add --transport http ${id} ${url}${options.join("")}`;
}
