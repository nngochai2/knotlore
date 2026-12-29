/** What a preview didn't read (ADR-0049 section 6): the previewed document's
 * warnings and its tables to look at, and those of the folder's others. */
import { ChevronDown, ChevronRight } from "lucide-react";
import { useState } from "react";

import type { Schemas } from "@/api/http";
import type { PreviewResult } from "@/lib/preview-graph";
import { plural } from "@/lib/utils";

type UnreadTable = PreviewResult["unread_tables"][number];
type DocumentToCheck = Pick<Schemas["DocumentToCheckOut"], "warnings" | "unread_tables">;

function tableLine({ position, heading, column, ids, id_count }: UnreadTable): string {
  const place = heading ? `Table ${position} under "${heading}"` : `Table ${position}`;
  const more = id_count > ids.length ? ` and ${id_count - ids.length} more` : "";
  return `${place}, ${column}: ${ids.join(", ")}${more}`;
}

function Findings({ warnings, unread_tables }: DocumentToCheck) {
  return (
    <>
      {warnings.length > 0 && (
        <ul className="m-0 list-none p-0 text-[var(--fail)]">
          {warnings.map((warning) => (
            <li key={warning}>Warning: {warning}</li>
          ))}
        </ul>
      )}
      {unread_tables.length > 0 && (
        <>
          <p className="m-0 mt-1 font-semibold">Tables to look at</p>
          <p className="m-0 text-[var(--ink-faint)]">
            Nothing was read from these. They may hold requirements, or only refer to other things.
          </p>
          <ul className="m-0 list-disc pl-4">
            {unread_tables.map((table) => (
              <li key={table.position}>{tableLine(table)}</li>
            ))}
          </ul>
        </>
      )}
    </>
  );
}

export function UnreadPanel({ preview }: { preview: PreviewResult }) {
  const [open, setOpen] = useState(true);
  const here = { warnings: preview.warnings, unread_tables: preview.unread_tables };
  const others = (preview.folder?.documents_to_check ?? []).filter((d) => d.document !== preview.folder?.document);
  const counts = [
    here.warnings.length > 0 && plural(here.warnings.length, "warning"),
    here.unread_tables.length > 0 && plural(here.unread_tables.length, "table") + " to look at",
    others.length > 0 && plural(others.length, "other document") + " to check",
  ].filter(Boolean);
  if (counts.length === 0) return null;

  return (
    <section
      aria-label="Not read"
      className="flex max-h-[45%] shrink-0 flex-col border-b border-[var(--border)] bg-[var(--surface)] text-xs"
    >
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
        className="flex cursor-pointer items-center gap-1.5 px-4 py-2 text-left font-semibold text-[var(--ink-muted)] hover:text-[var(--ink)]"
      >
        {open ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
        To check
        <span className="font-normal text-[var(--ink-faint)]">· {counts.join(", ")}</span>
      </button>
      {open && (
        <div className="min-h-0 overflow-y-auto px-4 pb-3 break-words">
          <Findings {...here} />
          {others.map((other) => (
            <div key={other.document} className="mt-2 border-t border-[var(--border)] pt-2">
              <p className="m-0 font-semibold">{other.document}</p>
              <Findings warnings={other.warnings} unread_tables={other.unread_tables} />
            </div>
          ))}
        </div>
      )}
    </section>
  );
}
