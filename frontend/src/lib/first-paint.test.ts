/** The theme is set before the app's script runs, so a device in dark mode
 * doesn't get a light page while it loads. */
/// <reference types="node" />
import { readFileSync } from "node:fs";
import path from "node:path";

import { describe, expect, it } from "vitest";

const html = readFileSync(path.resolve(import.meta.dirname, "../../index.html"), "utf8");
const head = /<head>([\s\S]*)<\/head>/.exec(html)?.[1] ?? "";
/** The classic scripts in the head: they run before anything is painted. */
const scripts = [...head.matchAll(/<script>([\s\S]*?)<\/script>/g)].map((m) => m[1]!);

function themeAtFirstPaint(deviceDark: boolean): string | undefined {
  const document = { documentElement: { dataset: {} as { theme?: string } } };
  const matchMedia = (query: string) => ({ matches: query === "(prefers-color-scheme: dark)" && deviceDark });
  for (const script of scripts) new Function("document", "window", "matchMedia", script)(document, { matchMedia }, matchMedia);
  return document.documentElement.dataset.theme;
}

describe("the first paint", () => {
  it("is dark on a dark device and light otherwise", () => {
    expect(themeAtFirstPaint(true)).toBe("dark");
    expect(themeAtFirstPaint(false)).toBe("light");
  });
});
