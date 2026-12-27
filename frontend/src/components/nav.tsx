import { useLayoutEffect, useState } from "react";
import { Link, NavLink, useLocation } from "react-router-dom";
import { CircleHelp, Moon, Plus, Sun } from "lucide-react";
import { CommandSearch } from "@/components/command-search";
import { Dialog, DialogContent, DialogDescription, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { onDeviceThemeChange, pages } from "@/lib/workspace";
import { usePageState } from "@/hooks/use-page-state";
import "./nav.css";

// The short segments cross over the continuous strand with a panel-coloured gap.
function strand(from: number, to: number) {
  return Array.from({ length: 101 }, (_, i) => {
    const t = from + ((to - from) * i) / 100;
    const x = 20 + 5.62 * (Math.sin(t) + 2 * Math.sin(2 * t));
    const y = 21.7 + 5.62 * (Math.cos(t) - 2 * Math.cos(2 * t));
    return `${i ? "L" : "M"}${x.toFixed(2)},${y.toFixed(2)}`;
  }).join(" ");
}

const mark = (
  <svg width="36" height="37" viewBox="0 0 40 40" fill="none" aria-hidden="true" strokeWidth="4" stroke="var(--accent)">
    <path d={strand(0, 2 * Math.PI) + "Z"} />
    {[0, 120, 240].map((angle) => (
      <g key={angle} transform={`rotate(${angle} 20 21.7)`}>
        <path d={strand(0.11, 0.5)} stroke="var(--surface)" strokeWidth="7" />
        <path d={strand(0.06, 0.56)} />
      </g>
    ))}
  </svg>
);

function ThemeSwitch() {
  const [override, setOverride] = usePageState<boolean | null>("workspace.dark", null);
  const [deviceDark, setDeviceDark] = useState(() => window.matchMedia?.("(prefers-color-scheme: dark)").matches ?? false);
  const dark = override ?? deviceDark;

  useLayoutEffect(() => onDeviceThemeChange(setDeviceDark), []);
  useLayoutEffect(() => {
    document.documentElement.dataset.theme = dark ? "dark" : "light";
  }, [dark]);

  return (
    <button className="theme-switch" aria-label="Toggle theme" aria-pressed={dark} onClick={() => setOverride(!dark)}>
      {dark ? <Sun /> : <Moon />}
    </button>
  );
}

export function WorkspaceNav() {
  const { pathname } = useLocation();
  useLayoutEffect(() => {
    // Reset before each page restores its own recorded scroll position.
    window.scrollTo(0, 0);
  }, [pathname]);

  return (
    <>
      <header className="workspace-header">
        <Link to="/" className="brand">{mark}Knotlore</Link>
        <span className="workspace-name" title={window.location.host}>{window.location.host}</span>
        <CommandSearch />
        <ThemeSwitch />
        <NavLink className="add-source" to="/ingest" aria-label="Add source">
          <Plus /><span>Add source</span>
        </NavLink>
      </header>
      <nav className="workspace-rail" aria-label="Workspace">
        {pages.map(({ to, name, Icon }) => (
          <NavLink key={to} to={to}><Icon />{name}</NavLink>
        ))}
        <Dialog>
          <DialogTrigger className="workspace-help"><CircleHelp />Help</DialogTrigger>
          <DialogContent>
            <DialogTitle>Shortcuts</DialogTitle>
            <DialogDescription className="mt-3">
              Press Ctrl K, ⌘ K or / to search the workspace. Use ↑ and ↓ to move, Enter to open a result and Esc to close.
            </DialogDescription>
            <p className="mt-3 text-sm">
              In Graph, drag to pan or move a node. Select a relationship to inspect or correct it.
              Ctrl/Cmd-click a second node to connect the two.
            </p>
          </DialogContent>
        </Dialog>
      </nav>
    </>
  );
}
