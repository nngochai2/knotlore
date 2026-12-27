import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import * as Dialog from "@radix-ui/react-dialog";
import { Search } from "lucide-react";
import { listConfigs } from "@/api/configs";
import { listInstances } from "@/api/instances";
import { useGraphSearch } from "@/hooks/use-graph-search";
import { workspaceCommands, type Command } from "@/lib/workspace";

export function CommandSearch() {
  const [open, setOpen] = useState(false);
  const returnTo = useRef<HTMLElement | null>(null);
  const navigate = useNavigate();

  useEffect(() => {
    function shortcut(event: KeyboardEvent) {
      if (event.defaultPrevented || event.isComposing || event.altKey || event.repeat) return;
      const modified = event.ctrlKey || event.metaKey;
      const toggle = modified && !event.shiftKey && event.key.toLowerCase() === "k";
      if (open) {
        if (toggle) {
          event.preventDefault();
          setOpen(false);
        }
        return;
      }
      if (!toggle && (modified || event.key !== "/")) return;
      const target = event.target;
      if (target instanceof HTMLElement && (
        target.isContentEditable || target.closest('input, textarea, select, [role="textbox"], [role="combobox"]')
      )) return;
      if (document.querySelector('[role="dialog"], [role="alertdialog"], [role="listbox"]')) return;
      event.preventDefault();
      returnTo.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
      setOpen(true);
    }
    window.addEventListener("keydown", shortcut);
    return () => window.removeEventListener("keydown", shortcut);
  }, [open]);

  function run({ to, nodeId }: Command) {
    setOpen(false);
    navigate(to, nodeId ? { state: { nodeId } } : undefined);
  }

  return (
    <Dialog.Root open={open} onOpenChange={setOpen}>
      <Dialog.Trigger className="workspace-find" aria-label="Search workspace" aria-keyshortcuts="Control+k Meta+k /">
        <Search /><span>Search or jump to…</span><kbd>Ctrl K</kbd>
      </Dialog.Trigger>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-50 bg-[#09192b66] backdrop-blur-[6px]" />
        <Dialog.Content
          className="workspace-search"
          aria-describedby="search-help"
          onCloseAutoFocus={(event) => {
            const previous = returnTo.current;
            returnTo.current = null;
            if (previous?.isConnected && previous !== document.body) {
              event.preventDefault();
              previous.focus({ preventScroll: true });
            }
          }}
        >
          <Dialog.Title className="sr-only">Search workspace</Dialog.Title>
          <Results run={run} />
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

function Results({ run }: { run: (command: Command) => void }) {
  const [text, setText] = useState("");
  const [cursor, setCursor] = useState(0);
  const term = text.trim();
  const instances = useQuery({ queryKey: ["instances"], queryFn: listInstances });
  const configs = useQuery({ queryKey: ["configs"], queryFn: listConfigs });
  const graph = useGraphSearch(text);
  const commands = workspaceCommands(term, instances.data?.instances ?? [], configs.data?.configs ?? [], graph.data?.nodes ?? []);
  const active = Math.min(cursor, commands.length - 1);
  const selected = commands[active];
  const unavailable = [
    instances.isError && "Sources",
    configs.isError && "Rules",
    graph.isError && "Graph",
  ].filter(Boolean).join(", ");
  const pending = instances.isLoading || configs.isLoading || (term !== "" && graph.isPending);

  useEffect(() => {
    document.getElementById(`command-${active}`)?.scrollIntoView({ block: "nearest" });
  }, [active, text]);

  return (
    <>
      <div className="flex items-center gap-2 border-b border-[var(--border)] pb-3.5">
        <Search />
        <input
          className="min-w-0 flex-1 rounded-lg p-2.5 text-[17px]"
          role="combobox"
          aria-label="Search workspace"
          aria-expanded="true"
          aria-autocomplete="list"
          aria-controls="workspace-results"
          aria-activedescendant={selected ? `command-${active}` : undefined}
          placeholder="Search or jump to…"
          value={text}
          onChange={(event) => {
            setText(event.target.value);
            setCursor(0);
          }}
          onKeyDown={(event) => {
            if (event.nativeEvent.isComposing || !selected) return;
            if (event.key === "ArrowDown" || event.key === "ArrowUp") {
              event.preventDefault();
              const step = event.key === "ArrowDown" ? 1 : -1;
              setCursor((active + step + commands.length) % commands.length);
            } else if (event.key === "Enter") {
              event.preventDefault();
              run(selected);
            }
          }}
        />
        <Dialog.Close aria-label="Close search"><kbd>Esc</kbd></Dialog.Close>
      </div>
      <div id="workspace-results" role="listbox" aria-label="Results">
        {commands.map((command, i) => (
          <div
            key={command.nodeId ? "node:" + command.nodeId : command.to}
            id={`command-${i}`}
            role="option"
            aria-selected={i === active}
            onMouseMove={() => setCursor(i)}
            onClick={() => run(command)}
          >
            <command.Icon />
            <span className="truncate font-semibold">{command.name}</span>
            <small className="ml-auto shrink-0 text-xs text-[var(--ink-muted)]">{command.hint}</small>
          </div>
        ))}
      </div>
      <div role="status" className="text-sm text-[var(--ink-muted)]">
        {pending ? <p className="pb-3">Searching…</p> : !selected && <p className="pb-3">No matches.</p>}
        {unavailable && <p className="pb-3">Search unavailable for {unavailable}.</p>}
      </div>
      <div id="search-help" className="border-t border-[var(--border)] pt-[13px] text-xs text-[var(--ink-muted)]">
        ↑ ↓ Navigate　 ↵ Open　 Esc Close
      </div>
    </>
  );
}
