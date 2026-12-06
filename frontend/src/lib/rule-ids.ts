/** A docx rule file's rule lists, and their rules' ids (ADR-0005): an id
 * is generated once when a rule is created, never edited, independent of
 * the rule's `name`. The prefixes follow the shipped rule files
 * (`cs-sql-view`, `ne-views`); the suffix is random, so renaming the rule
 * later can't make the id look stale. */

export const RULE_LISTS = [
  { list: "category_signals", group: "Category signals", prefix: "cs" },
  { list: "named_extractions", group: "Named extractions", prefix: "ne" },
] as const;

export type RuleList = (typeof RULE_LISTS)[number]["list"];

const ALPHABET = "0123456789abcdefghijklmnopqrstuvwxyz";

export function newRuleId(list: RuleList, taken: ReadonlySet<string>, random: () => number = Math.random): string {
  const prefix = RULE_LISTS.find((l) => l.list === list)!.prefix;
  for (;;) {
    let suffix = "";
    for (let i = 0; i < 6; i++) suffix += ALPHABET[Math.floor(random() * ALPHABET.length)];
    const id = `${prefix}-${suffix}`;
    if (!taken.has(id)) return id;
  }
}
