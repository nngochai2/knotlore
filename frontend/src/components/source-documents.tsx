/** A source's documents (#211): what each one's last reading came to, searched
 * and filtered on the server, with what each has in the graph. */
import * as React from "react";
import { Link } from "react-router-dom";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { getDocumentNodes } from "@/api/graph";
import { DOCUMENT_PAGE, listDocuments, type DocumentFilter, type Instance, type SourceDocument } from "@/api/instances";
import { apiErrorMessage, type Schemas } from "@/api/http";
import { listJobs } from "@/api/jobs";
import { removeFile } from "@/api/uploads";
import { useConfirm } from "@/components/confirm-dialog";
import { RemovedFiles } from "@/components/removed-files";
import { UploadPanel } from "@/components/upload-panel";
import { toast } from "@/hooks/use-toast";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useDebouncedValue } from "@/hooks/use-debounced-value";
import { usePageState } from "@/hooks/use-page-state";
import { justReadNotice } from "@/lib/add-source";
import { DOCUMENT_STATES, documentName, latestRunNotice, requirementCount } from "@/lib/documents";
import { entityTypeName } from "@/lib/type-names";
import { cn } from "@/lib/utils";

/** One column template for the header and every row, so they line up. */
const COLUMNS = "grid gap-x-3.5 gap-y-1.5 px-4 lg:grid-cols-[minmax(0,1fr)_6rem_7rem_11rem_7rem]";
/** A message longer than this is cut to two lines until asked for. */
const LONG_MESSAGE = 160;

type InGraph = Schemas["DocumentNodesOut"];

function Message({ text, failed }: { text: string; failed: boolean }) {
  const [open, setOpen] = React.useState(false);
  const long = text.length > LONG_MESSAGE;
  return (
    <div className={cn("mt-1 text-xs", failed ? "text-[var(--fail)]" : "text-[var(--warn)]")}>
      <p className={cn("whitespace-pre-wrap", long && !open && "line-clamp-2")}>{text}</p>
      {long && (
        <button type="button" className="cursor-pointer underline" onClick={() => setOpen(!open)}>
          {open ? "Show less" : "Show all"}
        </button>
      )}
    </div>
  );
}

function Row({
  document,
  sourceType,
  inGraph,
  onRemove,
}: {
  document: SourceDocument;
  sourceType: string;
  inGraph?: InGraph;
  /** For an uploaded file: a mounted folder's can't be removed here. */
  onRemove?: () => void;
}) {
  const { folder, name } = documentName(document.label, document.doc_id);
  const state = DOCUMENT_STATES[document.state];
  const notes = sourceType === "obsidian";
  const held = !notes
    ? requirementCount(inGraph?.requirements, document.last_read_at)
    : inGraph?.type
      ? entityTypeName(inGraph.type)
      : "—";
  // A failed reading leaves what an earlier one put in the graph.
  const earlier = document.state === "failed" && inGraph && inGraph.nodes > 0 ? document.last_read_at : null;
  return (
    <li className={cn(COLUMNS, "rounded-lg border border-[var(--border)] py-3 text-sm [overflow-wrap:anywhere]")}>
      <div className="min-w-0">
        <span className="text-[var(--ink-faint)]">{folder}</span>
        <span className="font-semibold text-[var(--ink)]">{name}</span>
        {document.error && <Message text={document.error} failed />}
        {earlier && (
          <p className="mt-1 text-xs text-[var(--ink-muted)]">
            The graph still shows what was read on {new Date(earlier).toLocaleString()}.
          </p>
        )}
        {document.warning && <Message text={document.warning} failed={false} />}
      </div>
      <div>
        <span className={cn("rounded-full px-2 py-0.5 text-[11px] font-semibold", state.style)}>{state.text}</span>
        {document.unread && <span className="mt-1 block text-[11px] text-[var(--warn)]">Not all read</span>}
      </div>
      <div className="text-xs text-[var(--ink-muted)]">
        <span className="lg:hidden">{notes ? "Type: " : "Requirements: "}</span>
        {held}
      </div>
      <div className="text-xs text-[var(--ink-muted)]">
        <span className="lg:hidden">Last read: </span>
        {document.last_read_at ? new Date(document.last_read_at).toLocaleString() : "Never"}
      </div>
      <div className="flex flex-wrap items-start gap-x-3 gap-y-1 text-xs lg:flex-col lg:items-end">
        {inGraph && inGraph.nodes > 0 && (
          <Link
            to="/graph"
            // A note is a node; a Word document only has nodes.
            state={notes ? { nodeId: document.doc_id } : { document: document.doc_id }}
            className="text-[var(--accent)] underline"
          >
            Open in graph
          </Link>
        )}
        {onRemove && (
          <button
            type="button"
            data-remove
            className="cursor-pointer text-[var(--fail)] underline"
            aria-label={`Remove ${name}`}
            onClick={onRemove}
          >
            Remove
          </button>
        )}
      </div>
    </li>
  );
}

export function SourceDocuments({ instance, runs }: { instance: Instance; runs: string }) {
  const key = `instance:${instance.id}.documents`;
  const [search, setSearch] = usePageState(`${key}.search`, "");
  const [filter, setFilter] = usePageState<DocumentFilter>(`${key}.filter`, "all");
  const [offset, setOffset] = usePageState(`${key}.offset`, 0);
  const q = useDebouncedValue(search, 250);

  const list = useQuery({
    queryKey: ["documents", instance.id, runs, q, filter, offset],
    queryFn: () => listDocuments(instance.id, { q, state: filter, offset }),
    placeholderData: keepPreviousData,
  });
  const documents = list.data?.documents ?? [];
  const ids = documents.map((d) => d.doc_id);
  // Asked for apart, so the list never waits for Neo4j.
  const graph = useQuery({
    queryKey: ["documentNodes", runs, ids],
    queryFn: () => getDocumentNodes(ids),
    enabled: instance.sinks.includes("neo4j") && ids.length > 0,
    retry: false,
  });
  const inGraph = new Map(graph.data?.documents.map((d) => [d.doc_id, d]));

  const ranNotCompleted = instance.last_status !== null && instance.last_status !== "completed";
  const latest = useQuery({
    queryKey: ["jobs", "latest", instance.id, runs],
    queryFn: () => listJobs({ instanceId: instance.id, limit: 1 }),
    enabled: instance.last_status === "failed" || (instance.last_status === "completed" && instance.source_type === "docx"),
  });
  const missed = instance.last_status === "completed" ? justReadNotice(latest.data?.jobs[0]) : null;
  const notice = ranNotCompleted ? latestRunNotice(instance.last_status, latest.data?.jobs[0]?.error ?? null) : null;

  // A run can leave fewer documents than the page shown starts at.
  const total = list.data?.total;
  React.useEffect(() => {
    if (total !== undefined && offset > 0 && offset >= total) setOffset(0);
  }, [total, offset, setOffset]);

  const confirm = useConfirm();
  const client = useQueryClient();
  // The button that had the focus goes with its row: the one that takes its
  // place gets it, or else the search box.
  const leaving = React.useRef<{ id: string; at: number } | null>(null);
  React.useEffect(() => {
    const gone = leaving.current;
    if (!gone || list.data?.documents.some((d) => d.doc_id === gone.id)) return;
    leaving.current = null;
    const buttons = document.querySelectorAll<HTMLElement>("[data-remove]");
    (buttons[Math.min(gone.at, buttons.length - 1)] ?? document.getElementById("document-search"))?.focus();
  }, [list.data]);
  const remove = useMutation({
    mutationFn: (document: SourceDocument) => removeFile(instance.id, document.file_id!),
    onSuccess: (_, removed) => {
      leaving.current = { id: removed.doc_id, at: documents.findIndex((d) => d.doc_id === removed.doc_id) };
    },
    onError: (error) => toast({ variant: "destructive", title: "Couldn't remove", description: apiErrorMessage(error) }),
    onSettled: () => {
      for (const name of ["uploadState", "documents", "removedFiles", "instance"]) {
        void client.invalidateQueries({ queryKey: [name, instance.id] });
      }
    },
  });
  async function askToRemove(document: SourceDocument) {
    const go = await confirm({
      title: `Remove ${document.label}?`,
      description:
        "Its requirements leave the graph with the next run. One with a link added by hand stays, and its link is marked. The file is kept for 30 days and can be restored.",
      confirmLabel: "Remove",
    });
    if (go) remove.mutate(document);
  }

  const counts = list.data?.counts;
  const filters: [DocumentFilter, string][] = [
    ["all", counts ? `All (${counts.all})` : "All"],
    ["problems", counts ? `With warnings or failures (${counts.warning + counts.failed})` : "With warnings or failures"],
  ];
  if (counts && (counts.unread > 0 || filter === "unread")) {
    filters.push(["unread", `Not all read (${counts.unread})`]);
  }

  return (
    <div className="mt-4">
      {notice && (
        <p
          role="status"
          className={cn(
            "mb-3 rounded-md p-2.5 text-sm [overflow-wrap:anywhere]",
            instance.last_status === "failed"
              ? "bg-[var(--fail-soft)] text-[var(--fail)]"
              : "bg-[var(--surface-2)] text-[var(--ink-muted)]",
          )}
        >
          {notice}{" "}
          <Link to="?tab=runs" replace className="underline">
            See runs
          </Link>
        </p>
      )}

      {missed && (
        <p role="status" className="mb-3 rounded-md bg-[var(--warn-soft)] p-2.5 text-sm text-[var(--warn)]">
          {missed}{" "}
          <Link to="?review=1" replace className="underline">
            Review rules
          </Link>
        </p>
      )}

      {instance.uploads && <UploadPanel instance={instance} runs={runs} />}

      <div className="mb-3 flex flex-wrap items-center gap-2">
        <Input
          type="search"
          id="document-search"
          aria-label="Search documents by name"
          placeholder="Search by name"
          className="w-full sm:w-72"
          value={search}
          onChange={(e) => {
            setSearch(e.target.value);
            setOffset(0);
          }}
        />
        {filters.map(([value, text]) => (
          <Button
            key={value}
            size="sm"
            variant="outline"
            aria-pressed={filter === value}
            className={cn(filter === value && "border-[var(--accent)] bg-[var(--accent-soft)]")}
            onClick={() => {
              setFilter(value);
              setOffset(0);
            }}
          >
            {text}
          </Button>
        ))}
      </div>

      {graph.isError && (
        <p className="mb-2 text-xs text-[var(--ink-muted)]">
          The graph can't be reached, so what each document has in it is left out.
        </p>
      )}
      {list.isPending && <p className="text-sm text-[var(--ink-faint)]">Loading documents…</p>}
      {list.isError && <p className="text-sm text-[var(--fail)]">Couldn't load this source's documents.</p>}
      {list.data && documents.length === 0 && (
        <p className="text-sm text-[var(--ink-faint)]">
          {list.data.counts.all === 0
            ? instance.uploads
              ? "No files yet. Add some above."
              : "No documents yet. They're listed once a run has read them."
            : "No documents match."}
        </p>
      )}

      {documents.length > 0 && (
        <>
          <div className={cn(COLUMNS, "mb-1.5 hidden border border-transparent text-xs font-semibold text-[var(--ink-faint)] lg:grid")}>
            <div>Document</div>
            <div>State</div>
            <div>{instance.source_type === "obsidian" ? "Type" : "Requirements"}</div>
            <div>Last read</div>
          </div>
          <ul className="flex flex-col gap-2">
            {documents.map((document) => (
              <Row
                key={document.doc_id}
                document={document}
                sourceType={instance.source_type}
                inGraph={inGraph.get(document.doc_id)}
                onRemove={document.file_id ? () => void askToRemove(document) : undefined}
              />
            ))}
          </ul>
        </>
      )}

      {total !== undefined && total > DOCUMENT_PAGE && (
        <div className="mt-3 flex items-center justify-between gap-2 text-xs text-[var(--ink-muted)]">
          <Button size="sm" variant="outline" disabled={offset === 0} onClick={() => setOffset(offset - DOCUMENT_PAGE)}>
            Previous
          </Button>
          <span>
            {offset + 1}–{Math.min(offset + DOCUMENT_PAGE, total)} of {total}
          </span>
          <Button
            size="sm"
            variant="outline"
            disabled={offset + DOCUMENT_PAGE >= total}
            onClick={() => setOffset(offset + DOCUMENT_PAGE)}
          >
            Next
          </Button>
        </div>
      )}

      {instance.uploads && <RemovedFiles instanceId={instance.id} runs={runs} />}
    </div>
  );
}
