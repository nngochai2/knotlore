import { useEffect, useRef, useState } from "react";
import { Code2, FileText, GitCommitHorizontal, Pause, Play, Waypoints } from "lucide-react";
import { Link } from "react-router-dom";
import { usePageState } from "@/hooks/use-page-state";
import { onColorSchemeChange } from "@/lib/graph-style";
import type { Highlight } from "@/lib/landing";
import { drawKnot, height, paintLight, width } from "@/lib/thread-knot";

const chipIcons: Record<string, typeof Waypoints> = {
  REQUIREMENT: FileText,
  COMMIT: GitCommitHorizontal,
  SOURCE_FILE: Code2,
};

function useMotion() {
  const [paused, setPaused] = usePageState("home.paused", false);
  const [reduced, setReduced] = useState(() => globalThis.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false);
  useEffect(() => {
    const media = window.matchMedia("(prefers-reduced-motion: reduce)");
    const sync = () => setReduced(media.matches);
    media.addEventListener("change", sync);
    return () => media.removeEventListener("change", sync);
  }, []);
  return {
    playing: !paused && !reduced,
    toggle() {
      setPaused(!paused && !reduced);
      setReduced(false);
    },
  };
}

export function ThreadKnot({ items }: { items: Highlight[] }) {
  const base = useRef<HTMLCanvasElement>(null);
  const light = useRef<HTMLCanvasElement>(null);
  const focus = useRef(-1);
  const clock = useRef(0);
  const dark = useRef(false);
  const { playing, toggle } = useMotion();
  const [visible, setVisible] = useState(false);

  useEffect(() => {
    const canvas = base.current!;
    const context = canvas.getContext("2d");
    if (!context) return;
    context.setTransform(2, 0, 0, 2, 0, 0);
    const redraw = () => {
      dark.current = document.documentElement.dataset.theme === "dark";
      drawKnot(context, dark.current);
    };
    redraw();
    return onColorSchemeChange(redraw);
  }, []);

  // Radix hides the app root from assistive technology while a modal is open.
  // Stop both the CSS drift and the canvas loop whenever the art is obscured.
  useEffect(() => {
    const root = document.getElementById("root")!;
    let inView = false;
    const sync = () => setVisible(inView && !document.hidden && root.getAttribute("aria-hidden") !== "true");
    const observer = new IntersectionObserver(([entry]) => {
      inView = entry.isIntersecting;
      sync();
    });
    observer.observe(base.current!);
    const modal = new MutationObserver(sync);
    modal.observe(root, { attributes: true, attributeFilter: ["aria-hidden"] });
    document.addEventListener("visibilitychange", sync);
    return () => {
      observer.disconnect();
      modal.disconnect();
      document.removeEventListener("visibilitychange", sync);
    };
  }, []);

  const moving = playing && visible;
  useEffect(() => {
    if (!moving) return;
    const context = light.current!.getContext("2d");
    if (!context) return;
    context.setTransform(2, 0, 0, 2, 0, 0);
    let last = 0;
    const tick = (now: number) => {
      if (last) clock.current += Math.min(60, now - last) / 1000;
      last = now;
      paintLight(context, clock.current, dark.current, focus.current);
      frame = requestAnimationFrame(tick);
    };
    let frame = requestAnimationFrame(tick);
    return () => {
      cancelAnimationFrame(frame);
      context.clearRect(0, 0, width, height);
    };
  }, [moving]);

  return (
    <div className="home-weave">
      <div className="home-knot" aria-hidden="true" style={{ animationPlayState: moving ? "running" : "paused" }}>
        <canvas ref={base} width={width * 2} height={height * 2} />
        <canvas ref={light} width={width * 2} height={height * 2} />
      </div>
      {items.map(({ id, label, type }, index) => {
        const Icon = chipIcons[type ?? ""] ?? Waypoints;
        return (
          <Link
            key={id}
            className="home-chip"
            data-slot={index}
            to="/graph"
            state={{ nodeId: id }}
            title={label}
            onPointerEnter={() => { focus.current = index; }}
            onPointerLeave={() => { focus.current = -1; }}
            onFocus={() => { focus.current = index; }}
            onBlur={() => { focus.current = -1; }}
          >
            <Icon />
            <span className="truncate">{label}</span>
          </Link>
        );
      })}
      <button className="home-motion" type="button" onClick={toggle} aria-label={playing ? "Pause motion" : "Play motion"}>
        {playing ? <Pause /> : <Play />}
      </button>
    </div>
  );
}
