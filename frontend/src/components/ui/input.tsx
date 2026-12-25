import * as React from "react";
import { cn } from "@/lib/utils";

export const Input = React.forwardRef<HTMLInputElement, React.InputHTMLAttributes<HTMLInputElement>>(
  ({ className, ...props }, ref) => (
    <input
      ref={ref}
      className={cn(
        "flex h-9 w-full rounded-md border border-[var(--control-border)] bg-[var(--surface)] px-3 py-1 text-sm text-[var(--ink)] shadow-sm transition-colors placeholder:text-[var(--control-strong)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--control-strong)] disabled:cursor-not-allowed disabled:opacity-50",
        className,
      )}
      {...props}
    />
  ),
);
Input.displayName = "Input";
