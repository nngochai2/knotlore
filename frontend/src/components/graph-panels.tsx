/** The Graph page's overlays (#13): the search card, the selected edge's
 * panel, the bar for the selected nodes, and the legend. */
import { useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { X } from "lucide-react";

import { searchNodes } from "@/api/graph";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { usePageState } from "@/hooks/use-page-state";
import {
  graphErrorMessage,
  relationshipTypes,
  sourceDocName,
  type GraphEdge,
  type GraphNode,
  type RelationshipType,
} from "@/lib/graph-view";
import { entityTypeName, relationshipTypeName } from "@/lib/type-names";
import { cn } from "@/lib/utils";

const CARD = "rounded-lg border border-[var(--border)] bg-[var(--surface)] shadow-lg";

export function SearchCard({ onPick }: { onPick: (node: GraphNode) => void }) {
  // Page state (#141): the search is still there when the user comes back.
  const [text, setText] = usePageState("graph.search", "");
  const [term, setTerm] = useState(() => text.trim());
  const [open, setOpen] = useState(false);

  useEffect(() => {
    const timer = setTimeout(() => setTerm(text.trim()), 200);
    return () => clearTimeout(timer);
  }, [text]);

  // Not on blur: Cytoscape keeps the input focused when the canvas is clicked.
  const card = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const closeOutside = (event: PointerEvent) => {
      if (!card.current?.contains(event.target as Node)) setOpen(false);
    };
    document.addEventListener("pointerdown", closeOutside, true);
    return () => document.removeEventListener("pointerdown", closeOutside, true);
  }, []);

  const query = useQuery({
    queryKey: ["graph-search", term],
    queryFn: () => searchNodes(term),
    enabled: term !== "",
  });

  return (
    <div ref={card} className={cn(CARD, "absolute top-3 left-3 z-20 w-80 p-2")}>
      <Input
        aria-label="Search the graph"
        placeholder="Name, requirement ID or work item"
        value={text}
        onChange={(event) => {
          setText(event.target.value);
          setOpen(true);
        }}
        onFocus={() => setOpen(true)}
        onKeyDown={(event) => event.key === "Escape" && setOpen(false)}
      />
      {open && term !== "" && (
        <div className="mt-1 max-h-72 overflow-y-auto text-sm">
          {query.isError ? (
            <p role="alert" className="px-2 py-1.5 text-[var(--fail)]">
              {graphErrorMessage(query.error)}
            </p>
          ) : !query.data ? (
            <p className="px-2 py-1.5 text-[var(--ink-muted)]">Searching…</p>
          ) : query.data.nodes.length === 0 ? (
            <p className="px-2 py-1.5 text-[var(--ink-muted)]">Nothing matches.</p>
          ) : (
            <SearchResults
              nodes={query.data.nodes}
              onPick={(node) => {
                setOpen(false);
                onPick(node);
              }}
            />
          )}
        </div>
      )}
    </div>
  );
}

export function SearchResults({ nodes, onPick }: { nodes: GraphNode[]; onPick: (node: GraphNode) => void }) {
  return (
    <ul>
      {nodes.map((node) => (
        <li key={node.id}>
          <button
            type="button"
            className="flex w-full cursor-pointer items-baseline justify-between gap-2 rounded px-2 py-1.5 text-left hover:bg-[var(--surface-2)]"
            onClick={() => onPick(node)}
          >
            <span className="truncate">{node.name}</span>
            <span className="shrink-0 text-[11px] text-[var(--ink-faint)]">
              {node.type !== null && entityTypeName(node.type)}
            </span>
          </button>
        </li>
      ))}
    </ul>
  );
}

function TypeSelect({
  value,
  onChange,
  className,
}: {
  className?: string;
  value: RelationshipType | undefined;
  onChange: (type: RelationshipType) => void;
}) {
  return (
    <Select value={value ?? ""} onValueChange={(next) => onChange(next as RelationshipType)}>
      <SelectTrigger aria-label="Relationship type" className={cn("h-8 w-44 text-xs", className)}>
        <SelectValue placeholder="Choose a type…" />
      </SelectTrigger>
      <SelectContent>
        {relationshipTypes.map((type) => (
          <SelectItem key={type} value={type}>
            {relationshipTypeName(type)}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}

export function EdgePanel({
  edge,
  from,
  to,
  busy,
  onRetype,
  onDelete,
  onClose,
}: {
  edge: GraphEdge;
  from: string;
  to: string;
  busy: boolean;
  onRetype: (type: RelationshipType) => void;
  onDelete: () => void;
  onClose: () => void;
}) {
  const [type, setType] = useState(edge.type as RelationshipType);
  const rows = [
    ["Relationship", relationshipTypeName(edge.type)],
    ["From", from],
    ["To", to],
    ["origin", edge.origin],
    ["rule_id", edge.rule_id ?? "—"],
    ["source_doc", sourceDocName(edge) ?? "—"],
  ];

  return (
    <aside aria-label="Edge" className={cn(CARD, "absolute top-3 right-3 z-20 w-80")}>
      <div className="flex items-center border-b border-[var(--border)] px-3 py-1.5">
        <span className="text-xs font-semibold">Edge</span>
        <Button variant="ghost" size="icon" title="Close" className="ml-auto text-[var(--ink-faint)]" onClick={onClose}>
          <X size={14} />
        </Button>
      </div>
      <dl className="px-3 py-2 text-xs">
        {rows.map(([label, value]) => (
          <div key={label} className="grid grid-cols-[80px_1fr] gap-2 py-0.5">
            <dt className="text-[var(--ink-faint)]">{label}</dt>
            <dd className="m-0 break-all">{value}</dd>
          </div>
        ))}
      </dl>
      {edge.properties["orphaned"] === true && (
        <p className="mx-3 mb-2 rounded-md bg-[var(--fail-soft)] p-2 text-xs text-[var(--fail)]">
          Orphaned: re-ingestion removed something this edge depends on.
        </p>
      )}
      <div className="flex flex-wrap gap-2 border-t border-[var(--border)] px-3 py-2">
        <TypeSelect value={type} onChange={setType} className="w-36" />
        <Button size="sm" variant="outline" disabled={busy || type === edge.type} onClick={() => onRetype(type)}>
          Retype
        </Button>
        <Button size="sm" variant="destructive" disabled={busy} onClick={onDelete}>
          Delete
        </Button>
      </div>
    </aside>
  );
}

/** Expanding one node, or connecting two in the order they were picked. */
export function SelectionBar({
  nodes,
  busy,
  onExpand,
  onCreate,
}: {
  nodes: GraphNode[];
  busy: boolean;
  onExpand: (node: GraphNode) => void;
  onCreate: (from: GraphNode, to: GraphNode, type: RelationshipType) => void;
}) {
  const [creating, setCreating] = useState(false);
  const [type, setType] = useState<RelationshipType>();
  const [first, second] = nodes;
  if (!first) return null;

  return (
    <div
      aria-label="Selection"
      role="group"
      className={cn(
        CARD,
        "absolute bottom-3 left-1/2 z-10 flex w-max max-w-[65%] -translate-x-1/2 items-center gap-3 px-3 py-2 text-xs",
      )}
    >
      {nodes.length === 1 ? (
        <>
          <span className="truncate font-semibold">{first.name}</span>
          <span className="text-[var(--ink-faint)]">{first.type !== null && entityTypeName(first.type)}</span>
          <Button size="sm" variant="outline" disabled={busy} onClick={() => onExpand(first)}>
            Expand
          </Button>
          <span className="text-[var(--ink-faint)]">Ctrl/Cmd-click a second node to connect them</span>
        </>
      ) : nodes.length === 2 && second ? (
        <>
          <span className="truncate font-semibold">
            {first.name} → {second.name}
          </span>
          {creating ? (
            <>
              <TypeSelect value={type} onChange={setType} />
              <Button size="sm" disabled={busy || !type} onClick={() => type && onCreate(first, second, type)}>
                Confirm
              </Button>
              <Button size="sm" variant="ghost" onClick={() => setCreating(false)}>
                Cancel
              </Button>
            </>
          ) : (
            <Button size="sm" onClick={() => setCreating(true)}>
              Create relationship
            </Button>
          )}
        </>
      ) : (
        <span className="text-[var(--ink-muted)]">
          {nodes.length} nodes selected. Select two to create a relationship.
        </span>
      )}
    </div>
  );
}

const EDGE_KEY = [
  ["explicit", "border-solid border-[var(--ink-faint)]"],
  ["extracted", "border-dashed border-[var(--ink-faint)]"],
  ["curated", "border-solid border-[var(--accent)]"],
  ["orphaned", "border-solid border-[var(--fail)]"],
] as const;

/** Shows or hides the relationship names on the edges (#143). */
export function EdgeNamesToggle({ checked, onChange }: { checked: boolean; onChange: (checked: boolean) => void }) {
  return (
    <label className="flex cursor-pointer items-center gap-1.5">
      <input
        type="checkbox"
        className="accent-[var(--accent)]"
        checked={checked}
        onChange={(event) => onChange(event.target.checked)}
      />
      Relationship names
    </label>
  );
}

export function Legend({
  colors,
  showNames,
  onShowNames,
}: {
  colors: Map<string, string>;
  showNames: boolean;
  onShowNames: (show: boolean) => void;
}) {
  return (
    <div aria-label="Legend" role="group" className={cn(CARD, "absolute bottom-3 left-3 z-10 px-3 py-2 text-[11px]")}>
      <ul className="max-h-48 overflow-y-auto">
        {[...colors].map(([type, color]) => (
          <li key={type} className="flex items-center gap-1.5">
            <span className="h-2.5 w-2.5 rounded-full" style={{ backgroundColor: color }} />
            {entityTypeName(type)}
          </li>
        ))}
      </ul>
      <ul className="mt-1.5 border-t border-[var(--border)] pt-1.5">
        {EDGE_KEY.map(([label, line]) => (
          <li key={label} className="flex items-center gap-1.5">
            <span className={cn("w-5 border-t-2", line)} />
            {label}
          </li>
        ))}
      </ul>
      <div className="mt-1.5 border-t border-[var(--border)] pt-1.5">
        <EdgeNamesToggle checked={showNames} onChange={onShowNames} />
      </div>
    </div>
  );
}
