import { useLayoutEffect, useState } from "react";
import { Link, NavLink, useLocation } from "react-router-dom";
import { CircleHelp, Moon, Plus, Sun } from "lucide-react";
import { CommandSearch } from "@/components/command-search";
import { Dialog, DialogContent, DialogDescription, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { onDeviceThemeChange, pages } from "@/lib/workspace";
import { usePageState } from "@/hooks/use-page-state";
import { KnotMark } from "@/components/knot-mark";
import "./nav.css";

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
        <Link to="/" className="brand"><KnotMark />Knotlore</Link>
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
