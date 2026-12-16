import { Link, NavLink } from "react-router-dom";
import { cn } from "@/lib/utils";

/** Persistent top nav shell (ADR-0013), amended to 4 tabs by ADR-0026 and
 * grown to MCP/Plugins by ADR-0033; the Graph tab is hidden until #13
 * (ADR-0026 amendment).
 * Colors match the validated prototype's vB-nav (prototype/loom-ui-flow). */
const TABS = [
  { to: "/ingest", label: "Ingest" },
  { to: "/rules", label: "Rules" },
  // The Graph tab ({ to: "/graph", label: "Graph" }) is hidden until the
  // graph page (#13) ships; ADR-0026 amendment (2026-12-15).
  { to: "/instances", label: "Instances" },
  { to: "/plugins", label: "MCP / Plugins" },
];

/** The "Knotlore" wordmark, in the shell's nav and the Landing page's
 * branding-only navbar (ADR-0023). In the shell it links back to `/`. */
export function Wordmark({ linked = false }: { linked?: boolean }) {
  const className =
    "text-sm font-bold tracking-tight text-[var(--ink)] no-underline";
  return linked ? (
    <Link to="/" className={className}>
      Knotlore
    </Link>
  ) : (
    <span className={className}>Knotlore</span>
  );
}

/** The header bar both navbars share. */
export function HeaderBar({ children }: { children: React.ReactNode }) {
  return (
    <header className="border-b border-[var(--border)] bg-[var(--surface)]">
      <div className="flex h-14 items-center gap-8 px-6">{children}</div>
    </header>
  );
}

export function TopNav() {
  return (
    <HeaderBar>
      {/* Back to the Landing page (ADR-0023 as amended) */}
      <Wordmark linked />
      <nav className="flex h-full gap-1">
        {TABS.map((tab) => (
          <NavLink
            key={tab.to}
            to={tab.to}
            className={({ isActive }) =>
              cn(
                "flex items-center border-b-2 px-3 text-sm font-medium transition-colors",
                isActive
                  ? "border-[var(--accent)] text-[var(--ink)] font-semibold"
                  : "border-transparent text-[var(--ink-muted)] hover:text-[var(--ink)]",
              )
            }
          >
            {tab.label}
          </NavLink>
        ))}
      </nav>
    </HeaderBar>
  );
}
