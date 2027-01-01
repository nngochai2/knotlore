/** Reviewing a suggested Word draft by what it reads (#184): which layouts are
 * on and off, what the preview says of each, and turning them off and on.
 *
 * A layout is off by not being in the draft; the schema has no switch. The
 * order matters: the first layout that reads a table takes it (ADR-0049). */
import type { ConfigData, Suggestion } from "@/api/configs";
import type { Schemas } from "@/api/http";
import { readPattern } from "@/lib/pattern-reading";
import { removeSuggestion } from "@/lib/suggest";

export type LayoutSummary = Schemas["LayoutSummaryOut"];
export type Example = Schemas["ExampleOut"];
export type Missed = Schemas["MissedOut"];

type Layout = { id: string; name?: string; id_pattern?: string };

/** What a config without layouts is reported as: the first-column rule. */
export const FIRST_COLUMN = "id-pattern-match";

/** What a folder preview's layouts read in all; each requirement is one
 * layout's. */
export function requirementTotal(summaries: LayoutSummary[] | undefined): number {
  return (summaries ?? []).reduce((sum, s) => sum + s.requirement_count, 0);
}

export function layoutsOf(data: ConfigData): Layout[] {
  return (data.layouts as Layout[] | undefined) ?? [];
}

export function isLayout(suggestion: Suggestion): boolean {
  return suggestion.path.join(".") === "layouts";
}

/** The id of the layout a suggestion would add. */
export const layoutIdOf = (suggestion: Suggestion) => (suggestion.value as Layout).id;

function withLayouts(data: ConfigData, layouts: Layout[]): ConfigData {
  const { layouts: _old, ...rest } = data;
  return layouts.length ? { ...rest, layouts } : rest;
}

export function turnOff(data: ConfigData, suggestion: Suggestion): ConfigData {
  return removeSuggestion(data, suggestion);
}

/** A drafted layout goes back where the draft had it; any other goes last. */
export function turnOn(data: ConfigData, suggestion: Suggestion, drafted: ConfigData): ConfigData {
  const layouts = layoutsOf(data);
  if (layouts.some((l) => l.id === layoutIdOf(suggestion))) return data;
  const order = layoutsOf(drafted).map((l) => l.id);
  const at = order.indexOf(layoutIdOf(suggestion));
  const before = at < 0 ? -1 : layouts.findIndex((l) => order.indexOf(l.id) > at || !order.includes(l.id));
  const next = [...layouts];
  next.splice(before < 0 ? next.length : before, 0, suggestion.value as Layout);
  return withLayouts(data, next);
}

/** The layout moved to the front, so that it is tried before the others. */
export function readFirst(data: ConfigData, id: string): ConfigData {
  const layouts = layoutsOf(data);
  return withLayouts(data, [...layouts.filter((l) => l.id === id), ...layouts.filter((l) => l.id !== id)]);
}

/** The layouts put back in the order `ids` has them; any it lacks stay last. */
export function inOrderOf(data: ConfigData, ids: string[]): ConfigData {
  const at = (layout: Layout) => (ids.includes(layout.id) ? ids.indexOf(layout.id) : ids.length);
  return withLayouts(data, [...layoutsOf(data)].sort((a, b) => at(a) - at(b)));
}

export type OnLayout = {
  id: string;
  title: string;
  /** What turns it off; none for a layout that wasn't suggested. */
  suggestion?: Suggestion;
  /** Absent while there is no preview, or when it reads nothing. */
  summary?: LayoutSummary;
  /** The last layout of a draft that came with some stays on: with none, the
   * first column of every table is read instead. */
  locked: boolean;
};

export function onLayouts(
  data: ConfigData,
  suggestions: Suggestion[],
  summaries: LayoutSummary[] | undefined,
  drafted: ConfigData,
): OnLayout[] {
  const layouts = layoutsOf(data);
  return layouts.map((layout) => {
    const suggestion = suggestions.find((s) => isLayout(s) && layoutIdOf(s) === layout.id);
    return {
      id: layout.id,
      title: suggestion?.label ?? layout.name ?? layout.id,
      suggestion,
      summary: summaries?.find((s) => s.id === layout.id),
      locked: layouts.length === 1 && layoutsOf(drafted).length > 0,
    };
  });
}

/** The layouts not in the draft: drafted ones turned off, then those likely to
 * hold requirements, the most rows in the sample first, then the rest. */
export function offLayouts(data: ConfigData, suggestions: Suggestion[]): Suggestion[] {
  const on = new Set(layoutsOf(data).map((l) => l.id));
  const rank = (s: Suggestion) => (s.applied ? 0 : s.likely ? 1 : 2);
  return suggestions
    .filter((s) => isLayout(s) && !on.has(layoutIdOf(s)))
    .sort((a, b) => rank(a) - rank(b) || (b.sample_count ?? 0) - (a.sample_count ?? 0) || a.id.localeCompare(b.id));
}

/** The IDs the draft's patterns match, as examples: "BR-123". A pattern that
 * can't be put in words is left out. */
export function expectedIds(data: ConfigData): string[] {
  const shared = data.id_pattern as string | undefined;
  const layouts = layoutsOf(data);
  const patterns = layouts.length ? layouts.map((l) => l.id_pattern ?? shared) : [shared];
  const read = patterns.map((p) => (p ? readPattern(p) : null));
  return [...new Set(read.filter((r): r is string => r !== null))];
}
