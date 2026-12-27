import { useQuery } from "@tanstack/react-query";
import { ArrowRight, ArrowUpRight, Network, Plug, Plus } from "lucide-react";
import { Link } from "react-router-dom";

import { getOverview } from "@/api/graph";
import { listInstances } from "@/api/instances";
import { runtimeQuery } from "@/api/runtime";
import { SourceIcon } from "@/components/source-icon";
import { ThreadKnot } from "@/components/thread-knot";
import { cardHref, highlights, homeAction, LANDING_CARDS } from "@/lib/landing";
import "./Landing.css";

// Keep the home preview small even when Graph can draw hundreds of nodes.
async function loadHighlights() {
  const { nodes, total_nodes } = await getOverview(32);
  return { items: highlights(nodes), total: total_nodes };
}

export function Landing() {
  const preview = useQuery({ queryKey: ["home", "highlights"], queryFn: loadHighlights });
  const runtime = useQuery(runtimeQuery);
  const sampleRoot = runtime.data?.docker?.sample_path;
  const sources = useQuery({ queryKey: ["instances"], queryFn: listInstances, enabled: !!sampleRoot });
  const action = homeAction(
    preview.isError ? undefined : preview.data?.total,
    sources.isError ? null : sampleRoot,
    sources.data?.instances.map((source) => source.source_path) ?? [],
  );

  return (
    <div className="thread-home">
      <div className="home-content">
        <section className="home-hero">
          <div className="home-copy">
            <div className="home-eyebrow">Knowledge workspace</div>
            <h1>Your knowledge,<br /><em>connected.</em></h1>
            <p>Link requirements, notes, and work items to the code they explain. Give your AI assistant the full story.</p>
            <div className="home-actions">
              <Link to={action.to}>
                {action.to === "/ingest" ? <Plus /> : <Network />}
                {action.title}
              </Link>
              <Link to="/plugins"><Plug />Connect assistant</Link>
            </div>
          </div>
          <ThreadKnot items={preview.isError ? [] : preview.data?.items ?? []} />
        </section>
        <div className="home-sources-heading">
          <h2 id="home-sources">Connect a source</h2>
          <Link to="/instances">View all sources <ArrowRight /></Link>
        </div>
        <nav aria-labelledby="home-sources" className="home-cards">
          {LANDING_CARDS.map((card) => (
            <Link key={card.sourceType} to={cardHref(card)}>
              <div>
                <SourceIcon type={card.sourceType} />
                <span><ArrowUpRight /></span>
              </div>
              <h3>{card.title}</h3>
              <p>{card.description}</p>
            </Link>
          ))}
        </nav>
      </div>
    </div>
  );
}
