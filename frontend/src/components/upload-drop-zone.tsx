/** Where Word files are dropped or picked (#212). It only hands them on, so
 * Add source can use it too (#213). */
import * as React from "react";

import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

/** What was dropped, with the folders apart: a browser lists one as a file. */
function dropped(data: DataTransfer): { files: File[]; folders: string[] } {
  const folders = [...data.items]
    .map((item) => item.webkitGetAsEntry?.())
    .filter((entry) => entry?.isDirectory)
    .map((entry) => entry!.name);
  return { files: [...data.files].filter((file) => !folders.includes(file.name)), folders };
}

export function UploadDropZone({
  onFiles,
  hint,
}: {
  onFiles: (files: File[], folders: string[]) => void;
  hint: string;
}) {
  // A file dropped beside the box would otherwise be opened by the browser.
  React.useEffect(() => {
    const ignore = (event: DragEvent) => {
      if (event.defaultPrevented || !event.dataTransfer?.types.includes("Files")) return;
      event.preventDefault();
      event.dataTransfer.dropEffect = "none";
    };
    window.addEventListener("dragover", ignore);
    window.addEventListener("drop", ignore);
    return () => {
      window.removeEventListener("dragover", ignore);
      window.removeEventListener("drop", ignore);
    };
  }, []);
  const input = React.useRef<HTMLInputElement>(null);
  const [over, setOver] = React.useState(false);
  return (
    <div
      onDragOver={(event) => {
        event.preventDefault();
        setOver(true);
      }}
      onDragLeave={(event) => {
        // Not when the pointer only moved onto the button inside.
        if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setOver(false);
      }}
      onDrop={(event) => {
        event.preventDefault();
        setOver(false);
        const { files, folders } = dropped(event.dataTransfer);
        onFiles(files, folders);
      }}
      className={cn(
        "flex flex-col items-center gap-2 rounded-lg border-2 border-dashed px-4 py-6 text-center",
        over ? "border-[var(--accent)] bg-[var(--accent-soft)]" : "border-[var(--border)]",
      )}
    >
      <p className="hidden text-sm text-[var(--ink-muted)] sm:block">Drop Word files here, or</p>
      <Button type="button" onClick={() => input.current?.click()}>
        Choose .docx files
      </Button>
      <input
        ref={input}
        type="file"
        multiple
        accept=".docx"
        hidden
        onChange={(event) => {
          onFiles([...(event.target.files ?? [])], []);
          // So picking the same files again is a change.
          event.target.value = "";
        }}
      />
      <p className="text-xs text-[var(--ink-faint)]">{hint}</p>
    </div>
  );
}
