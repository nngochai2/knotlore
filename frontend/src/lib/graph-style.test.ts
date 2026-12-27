/** Dark mode (#140): Cytoscape draws on a canvas, so it can't follow the
 * theme variables by itself when the device changes scheme. */
import { afterEach, describe, expect, it, vi } from "vitest";

import { graphStyle, onColorSchemeChange } from "@/lib/graph-style";
import { onDeviceThemeChange } from "@/lib/workspace";

type Listener = () => void;

function fakeMatchMedia() {
  const listeners = new Set<Listener>();
  const query = {
    addEventListener: (_: "change", listener: Listener) => listeners.add(listener),
    removeEventListener: (_: "change", listener: Listener) => listeners.delete(listener),
  };
  const matchMedia = vi.fn((_: string) => query);
  vi.stubGlobal("matchMedia", matchMedia);
  return { matchMedia, listeners, flip: () => listeners.forEach((listener) => listener()) };
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("onDeviceThemeChange", () => {
  it("calls back when the device switches between light and dark", () => {
    const media = fakeMatchMedia();
    const redraw = vi.fn();
    onDeviceThemeChange(redraw);
    expect(media.matchMedia).toHaveBeenCalledWith("(prefers-color-scheme: dark)");
    media.flip();
    expect(redraw).toHaveBeenCalledOnce();
  });

  it("stops listening once cleaned up", () => {
    const media = fakeMatchMedia();
    const redraw = vi.fn();
    const stop = onDeviceThemeChange(redraw);
    stop();
    media.flip();
    expect(redraw).not.toHaveBeenCalled();
    expect(media.listeners.size).toBe(0);
  });

  it("does nothing where matchMedia is missing", () => {
    vi.stubGlobal("matchMedia", undefined);
    expect(() => onDeviceThemeChange(vi.fn())()).not.toThrow();
  });
});

it("redraws on applied theme changes and disconnects with the canvas", () => {
  const observe = vi.fn();
  const disconnect = vi.fn();
  const redraw = vi.fn();
  vi.stubGlobal("document", { documentElement: {} });
  vi.stubGlobal("MutationObserver", class {
    observe = observe;
    disconnect = disconnect;
    constructor(callback: () => void) { expect(callback).toBe(redraw); }
  });
  const stop = onColorSchemeChange(redraw);
  expect(observe).toHaveBeenCalledWith(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
  stop();
  expect(disconnect).toHaveBeenCalledOnce();
});

describe("graphStyle", () => {
  it("takes every colour from the theme, none fixed", () => {
    const names: string[] = [];
    const style = graphStyle((name) => {
      names.push(name);
      return `theme(${name})`;
    });
    const colours = style.flatMap((block) =>
      Object.entries(("style" in block ? block.style : {}) as Record<string, unknown>)
        .filter(([key]) => key === "color" || key.endsWith("-color"))
        .map(([, value]) => value),
    );
    expect(colours.length).toBeGreaterThan(0);
    for (const colour of colours) expect(colour).toMatch(/^theme\(--[\w-]+\)$/);
    expect(names).toEqual(expect.arrayContaining(["--ink", "--ink-muted", "--surface"]));
  });
});
