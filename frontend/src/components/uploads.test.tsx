/** What an upload source's page says (#212). */
import { renderToString } from "react-dom/server";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";

import type { RemovedFile, UploadState } from "@/api/uploads";
import { RemovedFileRow } from "@/components/removed-files";
import { UploadNotes } from "@/components/upload-panel";
import { UploadReport } from "@/components/upload-report";
import type { UploadItem } from "@/lib/uploads";
import { sourcePlace } from "@/lib/registry";

const text = (element: React.ReactElement) =>
  renderToString(<MemoryRouter>{element}</MemoryRouter>)
    .replaceAll("<!-- -->", "")
    .replace(/<[^>]*>/g, " ")
    .replaceAll("&#x27;", "'")
    .replace(/\s+/g, " ");

const state = (over: Partial<UploadState>): UploadState => ({
  rules: "ok",
  rules_changed: false,
  unread: false,
  names: [], removes_at: null,
  log: [],
  ...over,
});

const notes = (over: Partial<UploadState>) => text(<UploadNotes state={state(over)} instanceId="s" />);

describe("before an upload", () => {
  it("says that a source that never ran only stores the files, with the way on", () => {
    expect(notes({ rules: "none" })).toContain("stored, but nothing reads them until someone chooses");
    expect(renderToString(<MemoryRouter><UploadNotes state={state({ rules: "none" })} instanceId="s" /></MemoryRouter>))
      .toContain('href="/ingest?instance_id=s"');
  });

  it("doesn't say that a run will start while one is going", () => {
    expect(notes({ unread: true })).toContain("waiting to be read");
    expect(text(<UploadNotes state={state({ unread: true })} instanceId="s" running />)).not.toContain("waiting");
  });

  it("warns that changed rules reach the older documents", () => {
    expect(notes({ rules_changed: true })).toContain("may lose requirements");
    expect(notes({})).not.toContain("requirements");
  });
});

describe("a batch", () => {
  const item = (id: number, name: string, over: Partial<UploadItem>): UploadItem => ({
    id,
    name,
    size: 10,
    sent: 0,
    state: "saved",
    ...over,
  });

  it("shows one progress, and the problems first", () => {
    const shown = text(
      <UploadReport
        onClose={() => {}}
        onRetry={() => {}}
        items={[
          item(1, "a.docx", {}),
          item(2, "notes.pdf", { state: "refused", message: "Not a .docx file." }),
          item(3, "broken.docx", { state: "failed", message: "broken.docx couldn't be read." }),
        ]}
      />,
    );

    expect(shown).toContain("1 of 2 saved on the server.");
    expect(shown).toContain("Failed: broken.docx couldn't be read.");
    expect(shown.indexOf("Failed: broken.docx")).toBeLessThan(shown.indexOf("Not sent: notes.pdf"));
    expect(shown).not.toContain("a.docx");
  });
});

describe("a removed file", () => {
  const file: RemovedFile = {
    file_id: "f",
    name: "Spec.docx",
    why: "removed",
    removed_at: "2027-01-01T10:00:00Z",
    expires_at: "2027-01-31T10:00:00Z",
    still_in_graph: true,
    name_in_use: false,
  };

  it("says when it goes for good, and that the graph still has it", () => {
    const shown = text(<RemovedFileRow file={file} busy={false} onRestore={() => {}} />);

    expect(shown).toContain(`deleted for good on ${new Date(file.expires_at).toLocaleDateString()}`);
    expect(shown).toContain("still in the graph");
  });
});

describe("where an upload source's documents are", () => {
  it("is not the server's path", () => {
    expect(sourcePlace({ source_path: "/data/uploads/abc", uploads: true }).path).toBe("Uploaded files");
    expect(sourcePlace({ source_path: "/sources/specs", uploads: false }).path).toBe("/sources/specs");
  });
});
