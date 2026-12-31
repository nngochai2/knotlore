/** A Word rule file's layouts in the Rules form (#184): in plain words, each
 * edited, moved or deleted here, and new ones added. A pattern shows only
 * behind "Edit the pattern". */
import { useEffect, useRef, useState } from "react";

import { configErrorMessage, idPatternFrom, type IdPattern } from "@/api/configs";
import { useConfirm } from "@/components/confirm-dialog";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import type { ConfigData, JsonSchema } from "@/lib/config-settings";
import {
  addLayout,
  addWarning,
  columnBy,
  deleteLayout,
  deleteWarning,
  layoutKinds,
  layoutList,
  layoutProblem,
  moveLayout,
  updateLayout,
  writesDifferently,
  type Kind,
  type Layout,
} from "@/lib/layouts";
import { readPattern } from "@/lib/pattern-reading";

export function LayoutsSection({
  schema,
  data,
  onChange,
  lines,
}: {
  schema: JsonSchema;
  data: ConfigData;
  onChange: (data: ConfigData) => void;
  /** Each layout's line in plain words, in order. */
  lines: string[];
}) {
  const confirm = useConfirm();
  const layouts = layoutList(data);
  const [open, setOpen] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [said, setSaid] = useState("");
  // Which button to focus once the list has moved.
  const focus = useRef<string | null>(null);
  useEffect(() => {
    if (!focus.current) return;
    document.getElementById(focus.current)?.focus();
    focus.current = null;
  }, [data]);

  const move = (layout: Layout, at: number, by: -1 | 1) => {
    const to = at + by;
    // At an end that button is disabled, so the focus goes to the other one.
    const way = to === 0 ? "down" : to === layouts.length - 1 ? "up" : by < 0 ? "up" : "down";
    focus.current = `${way}-${layout.id}`;
    setSaid(`${layout.name} moved to position ${to + 1} of ${layouts.length}.`);
    onChange(moveLayout(data, layout.id, by));
  };

  const remove = async (layout: Layout) => {
    const confirmed = await confirm({
      title: `Delete ${layout.name}?`,
      description: deleteWarning(data),
      confirmLabel: "Delete layout",
    });
    if (confirmed) onChange(deleteLayout(data, layout.id));
  };

  const add = async (kind: Kind) => {
    const warning = addWarning(data);
    if (warning) {
      const confirmed = await confirm({ title: "Add the first layout?", description: warning, confirmLabel: "Add layout" });
      if (!confirmed) return;
    }
    const next = addLayout(data, kind);
    setAdding(false);
    setOpen(layoutList(next).at(-1)!.id);
    onChange(next);
  };

  return (
    <section aria-label="Layouts" className="my-3">
      <p className="m-0 text-xs text-[var(--ink-muted)]">
        {layouts.length === 0
          ? "No layouts: the first column of every table is read."
          : "A table or paragraph goes to the first layout in this list that can read it."}
      </p>
      <ol className="m-0 mt-2 list-none space-y-2 p-0">
        {layouts.map((layout, at) => {
          const problem = layoutProblem(layout);
          const isOpen = open === layout.id;
          const name = layout.name || "this layout";
          return (
            <li key={layout.id} className="rounded-lg border border-[var(--border)] bg-[var(--surface)] p-3">
              <p className="m-0 flex gap-2 break-words">
                <span className="font-semibold text-[var(--ink-faint)]">{at + 1}.</span>
                <span className="min-w-0">
                  <span className="block font-medium">{layout.name}</span>
                  {/* The line in plain words starts with the name. */}
                  <span className="block text-xs text-[var(--ink-muted)]">{lines[at]?.replace(`${layout.name}: `, "")}</span>
                </span>
              </p>
              {problem && <p className="m-0 mt-1 text-xs text-[var(--fail)]">{problem}</p>}
              <div className="mt-2 flex flex-wrap gap-2">
                <Button size="sm" variant="outline" aria-expanded={isOpen} aria-label={`${isOpen ? "Close" : "Edit"} ${name}`} onClick={() => setOpen(isOpen ? null : layout.id)}>
                  {isOpen ? "Close" : "Edit"}
                </Button>
                <Button id={`up-${layout.id}`} size="sm" variant="outline" disabled={at === 0} aria-label={`Move ${name} up`} onClick={() => move(layout, at, -1)}>
                  Move up
                </Button>
                <Button id={`down-${layout.id}`} size="sm" variant="outline" disabled={at === layouts.length - 1} aria-label={`Move ${name} down`} onClick={() => move(layout, at, 1)}>
                  Move down
                </Button>
                <Button size="sm" variant="outline" aria-label={`Delete ${name}`} onClick={() => void remove(layout)}>
                  Delete
                </Button>
              </div>
              {isOpen && <LayoutForm data={data} layout={layout} onChange={onChange} />}
            </li>
          );
        })}
      </ol>
      <p role="status" className="sr-only">
        {said}
      </p>
      <div className="mt-2 flex flex-wrap items-center gap-2">
        <Button size="sm" variant="outline" aria-expanded={adding} onClick={() => setAdding(!adding)}>
          Add layout
        </Button>
        {adding &&
          layoutKinds(schema).map(({ kind, title }) => (
            <Button key={kind} size="sm" variant="ghost" className="h-auto whitespace-normal text-left" onClick={() => void add(kind)}>
              {title}
            </Button>
          ))}
      </div>
    </section>
  );
}

export function LayoutForm({
  data,
  layout,
  onChange,
}: {
  data: ConfigData;
  layout: Layout;
  onChange: (data: ConfigData) => void;
}) {
  const set = (patch: Partial<Layout>) => onChange(updateLayout(data, layout.id, patch));
  const id = (name: string) => `${name}-${layout.id}`;
  return (
    <div className="mt-3 space-y-3 border-t border-[var(--border)] pt-3 text-xs">
      <label className="block font-semibold" htmlFor={id("name")}>
        Name
        <Input id={id("name")} className="mt-1 font-normal" value={layout.name ?? ""} onChange={(e) => set({ name: e.target.value })} />
      </label>
      {layout.kind === "table" &&
        (["id", "text"] as const).map((field) => (
          <Column key={field} field={field} layout={layout} idFor={id} set={set} />
        ))}
      {layout.kind === "card" && (
        <>
          <Names label="Label before the ID" id={id("id-labels")} names={layout.id_labels ?? []} onChange={(v) => set({ id_labels: v })} />
          <Names label="Label before the text" id={id("text-labels")} names={layout.text_labels ?? []} onChange={(v) => set({ text_labels: v })} />
        </>
      )}
      {layout.kind === "paragraph" && (
        <label className="flex items-center gap-2 font-semibold">
          <input type="checkbox" checked={layout.reads_on === true} onChange={(e) => set({ reads_on: e.target.checked || undefined })} />
          Also take the paragraphs below
        </label>
      )}
      <IdLooks data={data} layout={layout} set={set} />
    </div>
  );
}

function Column({
  field,
  layout,
  idFor,
  set,
}: {
  field: "id" | "text";
  layout: Layout;
  idFor: (name: string) => string;
  set: (patch: Partial<Layout>) => void;
}) {
  const what = field === "id" ? "ID" : "Text";
  const headers = layout[`${field}_headers`] ?? [];
  const column = layout[`${field}_column`];
  const otherwise = field === "id" ? "column 1" : "the cell after the ID";
  return (
    <fieldset className="m-0 space-y-1.5 border-0 p-0">
      <legend className="font-semibold">{what} column</legend>
      <Names
        label="Found by its header"
        id={idFor(`${field}-headers`)}
        names={headers}
        onChange={(v) => set(columnBy(field, { headers: v }))}
      />
      <label className="block text-[var(--ink-muted)]" htmlFor={idFor(`${field}-column`)}>
        Or by its number, counted from 1
        <Input
          id={idFor(`${field}-column`)}
          type="number"
          min={1}
          className="mt-1 w-24"
          value={column ?? ""}
          onChange={(e) => set(columnBy(field, { column: e.target.value === "" ? undefined : Math.max(1, Math.trunc(Number(e.target.value))) }))}
        />
      </label>
      {!headers.length && column === undefined && <p className="m-0 text-[var(--ink-faint)]">With neither: {otherwise}.</p>}
    </fieldset>
  );
}

/** A list of names: each removable, and a box to add one. */
function Names({ label, id, names, onChange }: { label: string; id: string; names: string[]; onChange: (names: string[]) => void }) {
  const [typed, setTyped] = useState("");
  const add = () => {
    const name = typed.trim();
    if (name && !names.includes(name)) onChange([...names, name]);
    setTyped("");
  };
  return (
    <div>
      <label className="block text-[var(--ink-muted)]" htmlFor={id}>
        {label}
      </label>
      {names.length > 0 && (
        <ul className="m-0 mt-1 flex list-none flex-wrap gap-1.5 p-0">
          {names.map((name) => (
            <li key={name} className="rounded-md border border-[var(--border)] px-1.5 py-0.5 break-all">
              {name}
              <button
                type="button"
                className="ml-1.5 cursor-pointer"
                aria-label={`Remove ${name} from ${label}`}
                onClick={() => onChange(names.filter((n) => n !== name))}
              >
                ×
              </button>
            </li>
          ))}
        </ul>
      )}
      <div className="mt-1 flex gap-2">
        <Input
          id={id}
          value={typed}
          placeholder="Another name"
          onChange={(e) => setTyped(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter") {
              e.preventDefault();
              add();
            }
          }}
        />
        <Button size="sm" variant="outline" disabled={!typed.trim()} onClick={add}>
          Add
        </Button>
      </div>
    </div>
  );
}

const NEW_IDS = "Requirements whose ID is written differently get new ids at the next run.";

function IdLooks({ data, layout, set }: { data: ConfigData; layout: Layout; set: (patch: Partial<Layout>) => void }) {
  const confirm = useConfirm();
  const [typed, setTyped] = useState("");
  const [found, setFound] = useState<{ for: string; result: IdPattern } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const own = layout.id_pattern !== undefined;
  const pattern = layout.id_pattern ?? String(data.id_pattern ?? "");
  const format = String((own ? layout.id_format : data.id_format) ?? "{}");
  const reading = readPattern(pattern) ?? "a pattern of its own";
  const id = `ids-${layout.id}`;
  // An answer is only for what was typed when it was asked.
  const result = found?.for === typed ? found.result : null;

  const check = async () => {
    setError(null);
    try {
      setFound({ for: typed, result: await idPatternFrom(data, layout.id, typed.split(/[,;\n]+/)) });
    } catch (e) {
      setFound(null);
      setError(configErrorMessage(e));
    }
  };
  const take = () => {
    if (!result) return;
    set({ id_pattern: result.id_pattern, id_format: result.id_format, id_flags: result.id_flags });
    setTyped("");
    setFound(null);
  };
  const same = async () => {
    const file = readPattern(String(data.id_pattern ?? "")) ?? "a pattern of its own";
    const confirmed = await confirm({
      title: "Read IDs the same way as the rest?",
      description: `${reading} becomes ${file}. ${NEW_IDS}`,
      confirmLabel: "Use the same",
    });
    if (confirmed) set({ id_pattern: undefined, id_format: undefined, id_flags: undefined });
  };

  return (
    <div className="space-y-1.5">
      <p className="m-0">
        <span className="font-semibold">IDs look like:</span> {reading}
        {!own && <span className="text-[var(--ink-faint)]"> (the same as the rest)</span>}
      </p>
      <label className="block text-[var(--ink-muted)]" htmlFor={id}>
        Change it: type example IDs from your documents, separated by commas
      </label>
      <div className="flex gap-2">
        <Input id={id} value={typed} placeholder="REQ-1, REQ-2.1" onChange={(e) => setTyped(e.target.value)} />
        <Button size="sm" variant="outline" disabled={!typed.trim()} onClick={() => void check()}>
          Check
        </Button>
      </div>
      {error && (
        <p role="alert" className="m-0 text-[var(--fail)]">
          {error}
        </p>
      )}
      {result && (
        <div role="status" className="rounded-md bg-[var(--warn-soft)] p-2 text-[var(--ink)]">
          <p className="m-0">
            {reading} → {readPattern(result.id_pattern) ?? "IDs like your examples"}. IDs like the old ones may no longer be read.
          </p>
          {writesDifferently(format, result) && <p className="m-0 mt-1 text-[var(--warn)]">{NEW_IDS}</p>}
          <Button size="sm" className="mt-1.5" onClick={take}>
            Use this
          </Button>
        </div>
      )}
      {own && (
        <button type="button" className="cursor-pointer underline" onClick={() => void same()}>
          Use the same as the rest
        </button>
      )}
      {own && (
        <details>
          <summary className="cursor-pointer text-[var(--ink-muted)]">Edit the pattern</summary>
          <Input
            aria-label="Pattern"
            className="mt-1 font-mono"
            value={layout.id_pattern}
            onChange={(e) => set({ id_pattern: e.target.value })}
          />
          <p className="m-0 mt-1 text-[var(--ink-faint)]">{NEW_IDS}</p>
        </details>
      )}
    </div>
  );
}
