/** The panels over the Rules page's preview graph (#11, ADR-0042): the
 * inspect panel for a clicked node or edge, and the "View as table" drawer
 * listing what the preview extracted, with the `rule_id` of each. */
import { ChevronDown, ChevronUp, X } from "lucide-react";

import { Button } from "@/components/ui/button";
import type { GraphSelection } from "@/components/preview-graph-canvas";
import { endpointName, type PreviewResult } from "@/lib/preview-graph";
import { entityTypeName, relationshipTypeName } from "@/lib/type-names";
import { cn, plural } from "@/lib/utils";

export function InspectPanel({ selection, onClose }: { selection: NonNullable<GraphSelection>; onClose: () => void }) {
  const rows: [string, React.ReactNode][] =
    selection.kind === "node"
      ? selection.node.entity
        ? [
            ["Name", selection.node.entity.name],
            ["Entity type", entityTypeName(selection.node.entity.type)],
            ["Origin", selection.node.entity.origin],
            ["Rule", selection.node.entity.rule_id ?? "—"],
            ["Id", selection.node.entity.id],
            ...propertyRows(selection.node.entity.properties),
          ]
        : [
            ["Name", selection.node.label],
            ["Id", selection.node.id],
            ["", "Not in this sample's output: another document's entity."],
          ]
      : [
          ["Relationship", relationshipTypeName(selection.edge.relationship.type)],
          ["Origin", selection.edge.relationship.origin],
          ["Rule", selection.edge.relationship.rule_id ?? "—"],
          ["From", endpointName(selection.edge.source, selection.edge.relationship.from_name)],
          ["To", endpointName(selection.edge.target, selection.edge.relationship.to_name)],
          ...propertyRows(selection.edge.relationship.properties),
        ];

  return (
    <aside
      aria-label="Inspect"
      className="absolute top-3 right-3 z-10 w-72 rounded-lg border border-[var(--border)] bg-[var(--surface)] shadow-lg"
    >
      <div className="flex items-center border-b border-[var(--border)] px-3 py-1.5">
        <span className="text-xs font-semibold">{selection.kind === "node" ? "Node" : "Edge"}</span>
        <Button variant="ghost" size="icon" title="Close" className="ml-auto text-[var(--ink-faint)]" onClick={onClose}>
          <X size={14} />
        </Button>
      </div>
      <dl className="max-h-80 overflow-y-auto px-3 py-2 text-xs">
        {rows.map(([label, value], i) => (
          <div key={i} className="grid grid-cols-[88px_1fr] gap-2 py-0.5">
            <dt className="break-words text-[var(--ink-faint)]">{label}</dt>
            <dd className="m-0 break-all">{value}</dd>
          </div>
        ))}
      </dl>
    </aside>
  );
}

function propertyRows(properties: Record<string, unknown>): [string, React.ReactNode][] {
  return Object.entries(properties).map(([key, value]) => [
    key,
    typeof value === "string" ? value : JSON.stringify(value),
  ]);
}

export function TableDrawer({
  preview,
  open,
  onToggle,
  className,
}: {
  preview: PreviewResult;
  open: boolean;
  onToggle: () => void;
  className?: string;
}) {
  return (
    <div
      className={cn(
        "absolute right-0 bottom-0 z-20 flex max-h-[45%] flex-col border-t border-[var(--border)] bg-[var(--surface)]",
        className,
      )}
    >
      <button
        type="button"
        onClick={onToggle}
        className="flex cursor-pointer items-center gap-1.5 px-4 py-2 text-xs font-semibold text-[var(--ink-muted)] hover:text-[var(--ink)]"
      >
        {open ? <ChevronDown size={14} /> : <ChevronUp size={14} />}
        {open ? "Hide table" : "View as table"}
        <span className="font-normal text-[var(--ink-faint)]">
          · {plural(preview.entities.length, "entity", "entities")}, {plural(preview.relationships.length, "relationship")}
        </span>
      </button>
      {open && (
        <div className="overflow-y-auto px-4 pb-3 text-xs">
          <table className="w-full border-collapse">
            <thead className="text-left text-[var(--ink-faint)]">
              <tr>
                <th className="py-1 pr-3 font-semibold">Entity</th>
                <th className="py-1 pr-3 font-semibold">Type</th>
                <th className="py-1 pr-3 font-semibold">Origin</th>
                <th className="py-1 pr-3 font-semibold">Rule</th>
              </tr>
            </thead>
            <tbody>
              {preview.entities.map((e) => (
                <tr key={e.id} className="border-t border-[var(--border)]">
                  <td className="py-1 pr-3">{e.name}</td>
                  <td className="py-1 pr-3">{entityTypeName(e.type)}</td>
                  <td className="py-1 pr-3">{e.origin}</td>
                  <td className="py-1 font-mono whitespace-nowrap">{e.rule_id ?? "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {preview.relationships.length > 0 && (
            <table className="mt-3 w-full border-collapse">
              <thead className="text-left text-[var(--ink-faint)]">
                <tr>
                  <th className="py-1 pr-3 font-semibold">From</th>
                  <th className="py-1 pr-3 font-semibold">Relationship</th>
                  <th className="py-1 pr-3 font-semibold">To</th>
                  <th className="py-1 pr-3 font-semibold">Origin</th>
                  <th className="py-1 pr-3 font-semibold">Rule</th>
                </tr>
              </thead>
              <tbody>
                {preview.relationships.map((r, i) => (
                  <tr key={i} className="border-t border-[var(--border)]">
                    <td className="py-1 pr-3">{endpointName(r.from_id, r.from_name)}</td>
                    <td className="py-1 pr-3">{relationshipTypeName(r.type)}</td>
                    <td className="py-1 pr-3">{endpointName(r.to_id, r.to_name)}</td>
                    <td className="py-1 pr-3">{r.origin}</td>
                    <td className="py-1 font-mono whitespace-nowrap">{r.rule_id ?? "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      )}
    </div>
  );
}
