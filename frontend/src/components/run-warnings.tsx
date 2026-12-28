import { cn } from "@/lib/utils";

/** A job's warnings about the whole run (#196), apart from those on its documents. */
export function RunWarnings({ warnings, className }: { warnings: string[]; className?: string }) {
  if (warnings.length === 0) return null;
  return (
    <ul className={cn("space-y-1 rounded-md bg-[var(--warn-soft)] p-2 text-sm text-[var(--warn)]", className)}>
      {warnings.map((warning) => (
        <li key={warning}>Warning: {warning}</li>
      ))}
    </ul>
  );
}
