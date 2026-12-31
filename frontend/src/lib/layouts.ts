/** Adding, editing, deleting and reordering layouts in the Rules form (#184).
 * The order matters: the first layout that reads a table or paragraph takes it
 * (ADR-0049). Only what was edited changes; the rest of a layout, and of the
 * config, stays as it was written. */
import type { IdPattern } from "@/api/configs";
import type { ConfigData, JsonSchema } from "@/lib/config-settings";

export type Kind = "table" | "card" | "heading" | "paragraph";

export type Layout = {
  id: string;
  name?: string;
  kind: Kind;
  id_headers?: string[];
  text_headers?: string[];
  id_column?: number;
  text_column?: number;
  id_labels?: string[];
  text_labels?: string[];
  reads_on?: boolean;
  id_pattern?: string;
  id_format?: string;
  id_flags?: string;
};

export const NO_LAYOUTS = "With no layouts, the first column of every table is read instead.";

export const FIRST_LAYOUT =
  "With layouts, only what a layout reads is read: the first column of every table no longer is. " +
  "Requirements read today and by no layout are removed at the next run.";

export function layoutList(data: ConfigData): Layout[] {
  return (data.layouts as Layout[] | undefined) ?? [];
}

function withList(data: ConfigData, layouts: Layout[]): ConfigData {
  if (layouts.length) return { ...data, layouts };
  const { layouts: _none, ...rest } = data;
  return rest;
}

/** The kinds a layout can be, as the schema titles them. */
export function layoutKinds(schema: JsonSchema): { kind: Kind; title: string }[] {
  const list = schema.properties?.layouts as { items?: { oneOf?: JsonSchema[] } } | undefined;
  return (list?.items?.oneOf ?? []).map((branch) => ({
    kind: branch.properties!.kind!.const as Kind,
    title: String(branch.title),
  }));
}

/** A new id, which no layout or rule has (ADR-0005). */
function newId(data: ConfigData, random: () => number): string {
  const taken = new Set(layoutList(data).map((l) => l.id));
  for (;;) {
    const id = `ly-${Math.floor(random() * 36 ** 6).toString(36).padStart(6, "0")}`;
    if (!taken.has(id)) return id;
  }
}

const NEW: Record<Kind, Omit<Layout, "id" | "kind">> = {
  table: { name: "New table layout" },
  card: { name: "New card layout", id_labels: ["ID"], text_labels: ["Description"] },
  heading: { name: "New heading layout" },
  paragraph: { name: "New paragraph layout" },
};

/** What to agree to before adding a layout: the first one turns first-column
 * reading off. */
export function addWarning(data: ConfigData): string | null {
  return layoutList(data).length === 0 ? FIRST_LAYOUT : null;
}

/** What deleting one of the layouts means. */
export function deleteWarning(data: ConfigData): string {
  const last = layoutList(data).length === 1 ? `${NO_LAYOUTS} ` : "";
  return `${last}A layout added again gets a new id. Nothing is written until you save.`;
}

/** A new layout at the end, so that it takes nothing from the others. */
export function addLayout(data: ConfigData, kind: Kind, random: () => number = Math.random): ConfigData {
  return withList(data, [...layoutList(data), { id: newId(data, random), kind, ...NEW[kind] }]);
}

export function deleteLayout(data: ConfigData, id: string): ConfigData {
  return withList(data, layoutList(data).filter((l) => l.id !== id));
}

/** The layout moved one place up (-1) or down (1). */
export function moveLayout(data: ConfigData, id: string, by: -1 | 1): ConfigData {
  const layouts = [...layoutList(data)];
  const from = layouts.findIndex((l) => l.id === id);
  const to = from + by;
  if (from < 0 || to < 0 || to >= layouts.length) return data;
  [layouts[from], layouts[to]] = [layouts[to]!, layouts[from]!];
  return withList(data, layouts);
}

/** The layout with `patch`'s settings; one set to undefined is taken out. */
export function updateLayout(data: ConfigData, id: string, patch: Partial<Layout>): ConfigData {
  return withList(
    data,
    layoutList(data).map((layout) => {
      if (layout.id !== id) return layout;
      const next: Record<string, unknown> = { ...layout, ...patch };
      for (const [key, value] of Object.entries(patch)) if (value === undefined) delete next[key];
      return next as Layout;
    }),
  );
}

/** Where a table layout finds its ID or text: by header names or by column
 * number, never both, so setting one takes the other out. */
export function columnBy(field: "id" | "text", to: { headers: string[] } | { column: number | undefined }): Partial<Layout> {
  return "headers" in to
    ? { [`${field}_headers`]: to.headers.length ? to.headers : undefined, [`${field}_column`]: undefined }
    : { [`${field}_column`]: to.column, [`${field}_headers`]: undefined };
}

/** What is wrong with a layout as it stands, in words. */
export function layoutProblem(layout: Layout): string | null {
  if (!layout.name?.trim()) return "Give it a name.";
  if (layout.kind === "card" && !layout.id_labels?.length) return "Add a label that stands before the ID.";
  if (layout.kind === "card" && !layout.text_labels?.length) return "Add a label that stands before the text.";
  return null;
}

/** Whether taking these ID settings writes some ID another way, which gives
 * requirements new ids. */
export function writesDifferently(currentFormat: string, found: IdPattern): boolean {
  return found.id_format !== currentFormat || found.examples.some((e) => e.before !== null && e.before !== e.after);
}
