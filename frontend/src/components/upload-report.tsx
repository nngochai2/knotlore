/** A batch's progress as a whole, and then what went wrong, file by file. */
import { Button } from "@/components/ui/button";
import { summary, type UploadItem } from "@/lib/uploads";

const PROBLEMS = { failed: "Failed", refused: "Not sent", skipped: "Skipped", stopped: "Stopped" } as const;

export function UploadReport({
  items,
  onClose,
  onRetry,
}: {
  items: UploadItem[];
  onClose: () => void;
  onRetry: () => void;
}) {
  if (items.length === 0) return null;
  const { total, saved, arriving, checking, finished, fraction, problems, retryable } = summary(items);
  const doing = [arriving && `${arriving} arriving`, checking && `${checking} being checked`].filter(Boolean).join(", ");
  return (
    <div className="rounded-lg border border-[var(--border)] p-3 text-sm [overflow-wrap:anywhere]">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p role="status" className="font-semibold text-[var(--ink)]">
          {total === 0
            ? // A stopped file may have arrived all the same.
              problems.some((item) => item.state === "stopped")
              ? "Uploading was stopped."
              : "No files were sent."
            : finished
              ? `${saved} of ${total} saved on the server.`
              : `Uploading: ${saved} of ${total} saved${doing && ` · ${doing}`}`}
        </p>
        <div className="flex gap-2">
          {retryable > 0 && (
            <Button size="sm" onClick={onRetry}>
              Try again ({retryable})
            </Button>
          )}
          {finished && (
            <Button size="sm" variant="outline" onClick={onClose}>
              Dismiss
            </Button>
          )}
        </div>
      </div>
      {!finished && (
        <>
          <progress className="mt-2 h-2 w-full accent-[var(--accent)]" value={fraction} max={1} aria-label="Upload progress" />
          <p className="text-xs text-[var(--ink-muted)]">Keep this window open until every file is saved.</p>
        </>
      )}
      {problems.length > 0 && (
        <ul className="mt-2 flex max-h-56 flex-col gap-1 overflow-y-auto">
          {problems.map((item) => (
            <li key={item.id} className={item.state === "skipped" || item.state === "stopped" ? "text-[var(--ink-muted)]" : "text-[var(--fail)]"}>
              <span className="font-semibold">{PROBLEMS[item.state as keyof typeof PROBLEMS]}: </span>
              {/* The server's messages name the file themselves. */}
              {!item.message
                ? item.name
                : item.message.includes(item.name)
                  ? item.message
                  : `${item.name} — ${item.message}`}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
