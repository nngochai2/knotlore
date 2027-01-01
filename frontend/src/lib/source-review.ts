/** Reviewing a source's saved Word rules (#215): what else uses them, what the
 * edited rules read next to the saved ones, and not saving over a change made
 * meanwhile. */
import { ApiError } from "@/api/http";
import type { Instance } from "@/api/instances";
import { sameConfig } from "@/lib/config-settings";
import { plural } from "@/lib/utils";

/** The other sources whose last run used these rules, by name. */
export function sharingSources(
  sources: Pick<Instance, "id" | "name" | "source_type" | "last_config_id">[],
  source: Pick<Instance, "id">,
  configId: string,
): string[] {
  return sources
    .filter((s) => s.id !== source.id && s.source_type === "docx" && s.last_config_id === configId)
    .map((s) => s.name);
}

export function listNames(names: string[]): string {
  return names.length < 2 ? (names[0] ?? "") : `${names.slice(0, -1).join(", ")} and ${names.at(-1)}`;
}

/** The first names of a long list, and how many are left. */
export function sharedBy(names: string[]): { shown: string[]; more: number } {
  return names.length > 3 ? { shown: names.slice(0, 2), more: names.length - 2 } : { shown: names, more: 0 };
}

/** "205 requirements (212 with the saved rules)", once the rules are edited. */
export function totalWith(now: number, saved: number | null, edited: boolean): string {
  const read = plural(now, "requirement");
  return edited && saved !== null ? `${read} (${saved} with the saved rules)` : read;
}

const NEXT_RUN = "The next run reads the documents again and removes requirements the rules no longer read.";

/** Why the edited rules have no count; null if they have one, or none was
 * asked for, as in "Edit rules" before Preview. */
export type Uncounted = "counting" | "failed" | null;
type Warning = {
  fewer: boolean;
  /** Said as a warning, though nothing is known to be fewer. */
  strong?: boolean;
  text: string;
  /** For a phone. */
  short: string;
};

/** What to say before Save, once the rules are edited. An equal or larger
 * number can still hide a swap, so only "fewer" is definite. */
export function saveWarning(saved: number | null, now: number | null, uncounted: Uncounted): Warning {
  if (uncounted === "counting") return calm("Counting what the edited rules read…");
  if (uncounted === "failed") {
    const text = "The preview failed, so what this edit removes isn't known.";
    return { fewer: false, strong: true, text, short: text };
  }
  if (saved === null || now === null) {
    return calm("The edited rules aren't counted yet. Save counts them first, and asks if they read fewer.");
  }
  if (now < saved) {
    return {
      fewer: true,
      text: `The edited rules read ${plural(saved - now, "fewer requirement")} than the saved ones. ${NEXT_RUN}`,
      short: `${plural(saved - now, "fewer requirement")} than the saved rules. The next run removes them.`,
    };
  }
  return {
    fewer: false,
    text: `${NEXT_RUN} Counts alone can't show whether they are the same requirements.`,
    short: "The next run removes what the rules no longer read.",
  };
}

const calm = (text: string): Warning => ({ fewer: false, text, short: text });

/** Before saving: counts what isn't counted yet, and asks when the edit reads
 * fewer or that can't be known. Counts already current were said beside Save. */
export async function guardRemoval(
  known: { saved: number | null; now: number | null },
  count: { saved: () => Promise<number>; now: () => Promise<number> },
  ask: (question: { title: string; description: string }) => Promise<boolean>,
  counting: (on: boolean) => void = () => {},
): Promise<boolean> {
  if (known.saved !== null && known.now !== null) return true;
  let saved: number;
  let now: number;
  counting(true);
  try {
    // Counting the edit reads the folder as it is now, so the saved rules are
    // counted again too: documents added since would hide a drop.
    saved = await count.saved();
    now = known.now ?? (await count.now());
  } catch {
    counting(false);
    return ask({
      title: "Save without counting?",
      description: `The folder couldn't be previewed, so what this edit removes isn't known. ${NEXT_RUN}`,
    });
  }
  counting(false);
  if (now >= saved) return true;
  return ask({ title: "Fewer requirements are read", description: saveWarning(saved, now, null).text });
}

export function runNotice(shared: string[]): string {
  const text =
    "Reads all documents again. Requirements the rules no longer read are removed, with their links. " +
    "Links you made by hand stay (their requirement is kept and marked), and links you removed stay removed.";
  if (shared.length === 0) return text;
  return `${text} Only this source runs now: ${listNames(shared)} ${shared.length === 1 ? "changes at its" : "change at their"} own next run.`;
}

/** Whether to save. The saved rules are read again, as often as they turn out
 * to differ from what the user last saw and agreed to replace. */
export async function guardSave(
  opened: unknown,
  latest: () => Promise<unknown>,
  saveAnyway: () => Promise<boolean>,
): Promise<"save" | "keep" | "deleted"> {
  let seen = opened;
  for (;;) {
    let now: unknown;
    try {
      now = await latest();
    } catch (error) {
      if (error instanceof ApiError && error.status === 404) return "deleted";
      throw error;
    }
    if (sameConfig(seen, now)) return "save";
    if (!(await saveAnyway())) return "keep";
    seen = now;
  }
}
