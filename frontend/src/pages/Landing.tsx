/** The Landing page (#21; spec §9; ADR-0023 as amended): the entry point
 * at `/`, outside the nav shell. A branding-only navbar, a compact hero,
 * one shortcut card per source (the whole card links into Ingest with it
 * pre-filled), a link to a blank Ingest form, and links for someone who
 * isn't starting an ingestion: the sample project's instances and the MCP
 * connection. Everything fits one desktop viewport; nothing scrolls. */
import { ArrowRight } from "lucide-react";
import { Link } from "react-router-dom";

import { HeaderBar, Wordmark } from "@/components/nav";
import { BLANK_INGEST_HREF, cardHref, LANDING_CARDS } from "@/lib/landing";

export function Landing() {
  return (
    <div className="flex min-h-screen flex-col">
      <HeaderBar>
        <Wordmark />
      </HeaderBar>

      <main className="mx-auto flex w-full max-w-[1180px] flex-1 flex-col justify-center px-6 py-10">
        <h1 className="m-0 max-w-[720px] text-[32px] leading-tight font-bold tracking-tight">
          Give your AI assistant the requirements and history your code doesn't contain.
        </h1>
        <p className="mt-3 mb-0 max-w-[640px] text-[15px] text-[var(--ink-muted)]">
          Knotlore turns your specs, notes and issue tracker into a knowledge graph with rule-driven extraction, and
          serves it to your assistant over MCP. Pick a source to ingest:
        </p>

        <nav aria-label="Sources" className="mt-8 grid grid-cols-3 gap-4">
          {LANDING_CARDS.map((card) => (
            <Link
              key={card.sourceType}
              to={cardHref(card)}
              className="group flex flex-col rounded-lg border border-[var(--border)] bg-[var(--surface)] px-5 py-4 no-underline transition-colors hover:border-[var(--accent)]"
            >
              <span className="flex items-center gap-2 text-[15px] font-semibold text-[var(--ink)]">
                {card.title}
                <ArrowRight
                  size={15}
                  className="text-[var(--ink-faint)] transition-colors group-hover:text-[var(--accent)]"
                />
              </span>
              <span className="mt-1.5 text-[13px] leading-relaxed text-[var(--ink-muted)]">{card.description}</span>
            </Link>
          ))}
        </nav>
        <p className="mt-3 mb-0 text-[13px]">
          <Link to={BLANK_INGEST_HREF} className="text-[var(--accent)] hover:underline">
            Or start from a blank form
          </Link>
        </p>

        <div className="mt-10 flex gap-6 border-t border-[var(--border)] pt-5 text-[13px]">
          <Link to="/instances" className="text-[var(--accent)] hover:underline">
            See what the sample project ingested
          </Link>
          <Link to="/plugins" className="text-[var(--accent)] hover:underline">
            Connect your AI assistant
          </Link>
        </div>
      </main>
    </div>
  );
}
