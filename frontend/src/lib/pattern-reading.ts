/** A plain reading of a regex, for people who don't read regexes (#155):
 * `\bBR[-\s]?(\d+)\b` reads as "BR-123". It covers what rule configs are
 * written with; anything else reads as `null`, and the page shows the
 * pattern itself rather than a wrong reading of it. */

/** Stands for text that varies. */
const ANY = "…";

/** ID prefixes before a number: `^(?P<prefix>BR|FR)…`, `^(?:FR)…`. */
const PREFIXES = /^\^?\((?:\?P<prefix>|\?:)((?:(?:\\.|[^()|\\])+\|)*(?:\\.|[^()|\\])+)\)(.*\\d.*)$/;
/** What may follow the number of an ID kept as written, such as `.2b`. */
const SUFFIXES = /\(\?:\[[^\]]*\]\\d\+\)\*(?:\[a-z\]\?)?/;

export function readPattern(pattern: string): string | null {
  const read = readBranches(pattern) ?? [pattern];
  const examples = read.flatMap((branch) => readExamples(branch) ?? [null]);
  if (examples.some((e) => e === null)) return null;
  const distinct = [...new Set(examples as string[])];
  if (distinct.length === 1) return distinct[0]!;
  return `${distinct.slice(0, -1).join(", ")} or ${distinct.at(-1)}`;
}

/** The two halves of a pattern for IDs written one way and IDs kept as written,
 * `^(?:FR-(\d+)|(?:FR)-\d+(?:\.\d+)*)$`; null for any other. */
function readBranches(pattern: string): string[] | null {
  if (!pattern.startsWith("^(?:") || !pattern.endsWith(")$")) return null;
  const inner = pattern.slice(4, -2);
  let depth = 0;
  for (let at = 0; at < inner.length; at++) {
    const char = inner[at];
    if (char === "\\") at++;
    else if (char === "[") {
      while (at < inner.length && inner[at] !== "]") at += inner[at] === "\\" ? 2 : 1;
    } else if (char === "(") depth++;
    else if (char === ")") depth--;
    else if (char === "|" && depth === 0) {
      const kept = inner.slice(at + 1);
      return SUFFIXES.test(kept) ? [`^${inner.slice(0, at)}$`, `^${kept}$`] : null;
    }
  }
  return null;
}

/** One example for each prefix: "BR-123", "FR-123", "NFR-123". */
function readExamples(pattern: string): (string | null)[] | null {
  const several = PREFIXES.exec(pattern);
  if (several) {
    const [, names, after] = several;
    const rest = after!.replace("(?P<number>", "(").replace(SUFFIXES, "");
    return names!.split("|").map((name) => readOne(name + rest));
  }
  return [readOne(pattern)];
}

function readOne(pattern: string): string | null {
  let at = 0;

  function alternatives(): string | null {
    const options: string[] = [];
    let current = "";
    while (at < pattern.length && pattern[at] !== ")") {
      if (pattern[at] === "|") {
        options.push(current);
        current = "";
        at++;
        continue;
      }
      const part = atom();
      if (part === null) return null;
      current += part;
    }
    options.push(current);
    return options.join(" or ");
  }

  /** One character, class or group, with its quantifier. */
  function atom(): string | null {
    const char = pattern[at++]!;
    if (char === "^" || char === "$") return "";
    if (char === "(") {
      if (pattern[at] === "?") {
        if (pattern[at + 1] !== ":") return null;
        at += 2;
      }
      const inner = alternatives();
      if (inner === null || pattern[at++] !== ")") return null;
      const q = quantifier();
      const grouped = inner.includes(" or ") ? `(${inner})` : inner;
      return q.optional ? `(${inner})` : grouped;
    }
    if (char === "[") return characterClass();
    if (char === "\\") return escape();
    if (char === ".") return repeated(ANY, quantifier());
    if ("*+?{".includes(char)) return null;
    const q = quantifier();
    if (q.optional) return `(${char})`;
    return char.repeat(q.count);
  }

  function escape(): string | null {
    const char = pattern[at++];
    if (char === undefined) return null;
    if (char === "b" || char === "B") return "";
    if (char === "s") {
      quantifier();
      return " ";
    }
    if (char === "d") {
      const q = quantifier();
      return "1234567890".slice(0, q.many ? 3 : q.count);
    }
    if (char === "w") return repeated("a", quantifier());
    // Any other letter or digit means something this doesn't read.
    if (/[A-Za-z0-9]/.test(char)) return null;
    const q = quantifier();
    return q.optional ? `(${char})` : char;
  }

  function characterClass(): string | null {
    const match = /^((?:\\.|[^\]\\])*)\]/.exec(pattern.slice(at));
    if (!match) return null;
    at += match[0].length;
    const body = match[1]!;
    const q = quantifier();
    // Separators: a dash if it's allowed, else a space.
    if (/^(?:\\s|\\-|\\\.|\.|-|‐|‑|_| )+$/.test(body)) return body.includes("-") ? "-" : " ";
    // A few letters to choose from, one of which may follow.
    if (/^[A-Za-z]{2,4}$/.test(body) && q.count === 1 && !q.many) return `(${body.split("").join("/")})`;
    return ANY;
  }

  function quantifier(): { optional: boolean; many: boolean; count: number } {
    const match = /^(?:[*+?]|\{(\d+)(,\d*)?\})\??/.exec(pattern.slice(at));
    if (!match) return { optional: false, many: false, count: 1 };
    at += match[0].length;
    const [text, count, open] = match;
    return {
      optional: text.startsWith("?") || text.startsWith("*") || count === "0",
      many: text.startsWith("+") || text.startsWith("*") || open !== undefined,
      count: count === undefined ? 1 : Number(count),
    };
  }

  function repeated(one: string, q: { many: boolean }): string {
    return q.many ? ANY : one;
  }

  const reading = alternatives();
  if (reading === null || at < pattern.length) return null;
  return reading.replace(/ +/g, " ").trim() || null;
}
