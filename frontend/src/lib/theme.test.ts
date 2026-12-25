/** Dark mode (#140): one palette, the theme variables in index.css, drives
 * every page, so nothing may paint itself a fixed light colour. */
/// <reference types="node" />
import { readFileSync, readdirSync } from "node:fs";
import path from "node:path";

import { describe, expect, it } from "vitest";

// Read from disk: Vitest blanks CSS imports, `?raw` ones included.
const SRC = path.resolve(import.meta.dirname, "..");
const sources: Record<string, string> = Object.fromEntries(
  readdirSync(SRC, { recursive: true, encoding: "utf8" })
    .map((file) => file.split(path.sep).join("/"))
    .filter((file) => /\.(tsx?|css)$/.test(file) && !file.endsWith(".test.ts") && file !== "api/schema.d.ts")
    .map((file) => [file, readFileSync(path.join(SRC, file), "utf8")]),
);
const indexCss = sources["index.css"] ?? "";

/** Fixed colours that stay right in both modes, so they're allowed. */
const ALLOWED = [
  // The dim behind a dialog: black at half opacity suits both modes.
  { file: "components/ui/dialog.tsx", match: "bg-black/50" },
  // The destructive button: a solid red with white text reads in both modes.
  { file: "components/ui/button.tsx", match: "bg-red-600 text-white hover:bg-red-700" },
];

/** Tailwind's own palette (not the theme's variables), plus black and white. */
const FIXED_COLOUR =
  /\b(?:bg|text|border|ring|ring-offset|placeholder|fill|stroke|outline|divide|from|to|via)-(?:white|black|(?:slate|gray|zinc|neutral|stone|red|orange|amber|yellow|lime|green|emerald|teal|cyan|sky|blue|indigo|violet|purple|fuchsia|pink|rose)-\d{2,3})\b/g;

function blocks(css: string): { light: string; dark: string } {
  const light = /^:root\s*\{([^}]*)\}/m.exec(css)?.[1] ?? "";
  const dark = /@media \(prefers-color-scheme: dark\)\s*\{\s*:root\s*\{([^}]*)\}/.exec(css)?.[1] ?? "";
  return { light, dark };
}

const declared = (block: string) => new Set([...block.matchAll(/(--[\w-]+)\s*:/g)].map((m) => m[1]));

describe("the theme", () => {
  it("finds the app's sources", () => {
    expect(Object.keys(sources)).toContain("components/ui/input.tsx");
  });

  it("uses no fixed Tailwind colour outside the allowed spots", () => {
    const hits: string[] = [];
    for (const [file, text] of Object.entries(sources)) {
      let rest = text;
      for (const allowed of ALLOWED) if (allowed.file === file) rest = rest.replace(allowed.match, "");
      for (const match of rest.matchAll(FIXED_COLOUR)) hits.push(`${file}: ${match[0]}`);
    }
    expect(hits).toEqual([]);
  });

  it("tells the browser it supports both schemes, so native controls follow the device", () => {
    expect(indexCss).toMatch(/color-scheme:\s*light dark;/);
  });

  it("gives every variable a dark value too", () => {
    const { light, dark } = blocks(indexCss);
    expect(declared(light).size).toBeGreaterThan(0);
    expect([...declared(light)].filter((name) => !declared(dark).has(name))).toEqual([]);
  });

  it("declares every theme variable the app uses", () => {
    const { light } = blocks(indexCss);
    const known = declared(light);
    const used = new Set<string>();
    for (const text of Object.values(sources)) {
      for (const m of text.matchAll(/var\((--[\w-]+)\)|color\("(--[\w-]+)"\)/g)) used.add(m[1] ?? m[2]);
    }
    used.delete("--font-sans"); // Tailwind's @theme, not the palette.
    expect([...used].filter((name) => !known.has(name))).toEqual([]);
  });
});
