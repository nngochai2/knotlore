/** How the Rules preview and the Graph page both draw a graph (ADR-0042):
 * labelled nodes, and edges styled per ADR-0017. */
import type cytoscape from "cytoscape";

/** Cytoscape can't read CSS variables, so resolve the theme's colours. */
export function themeColors(element: Element): (name: string) => string {
  const css = getComputedStyle(element);
  return (name) => css.getPropertyValue(name).trim();
}

/** Calls `redraw` whenever the device switches between light and dark (#140),
 * since colours resolved for a canvas don't update with the CSS. Returns the
 * cleanup. */
export function onColorSchemeChange(redraw: () => void): () => void {
  if (typeof globalThis.matchMedia !== "function") return () => {};
  const query = globalThis.matchMedia("(prefers-color-scheme: dark)");
  query.addEventListener("change", redraw);
  return () => query.removeEventListener("change", redraw);
}

export function graphStyle(color: (name: string) => string): cytoscape.StylesheetJsonBlock[] {
  const edgeColor = { gray: color("--ink-faint"), blue: color("--accent"), red: color("--fail") };
  return [
    {
      selector: "node",
      style: {
        label: "data(label)",
        "font-size": 12,
        color: color("--ink"),
        "text-valign": "bottom",
        "text-margin-y": 4,
        "text-wrap": "ellipsis",
        "text-max-width": "140px",
        width: 22,
        height: 22,
        "background-color": color("--accent-soft"),
        "border-width": 2,
        "border-color": color("--accent"),
      },
    },
    {
      selector: "edge",
      style: {
        width: 1.5,
        "curve-style": "bezier",
        "target-arrow-shape": "triangle",
        label: "data(label)",
        "font-size": 10,
        color: color("--ink-muted"),
        "text-rotation": "autorotate",
        "text-background-color": color("--surface"),
        "text-background-opacity": 1,
        // In a canvas too narrow to read them, leave them out (#79).
        "min-zoomed-font-size": 7,
      },
    },
    { selector: "edge.dashed", style: { "line-style": "dashed" } },
    ...(["gray", "blue", "red"] as const).map((name) => ({
      selector: `edge.${name}`,
      style: { "line-color": edgeColor[name], "target-arrow-color": edgeColor[name] },
    })),
  ];
}
