import type { DockerRuntime } from "@/api/runtime";

/** Source/sink display labels, shared by Ingest and Instances — mirrors
 * the backend's registered source_types (app/pipeline/registry.py's
 * SOURCES) and sink_types (SINKS, minus the test-only "dryrun"). Only
 * "neo4j" is wired to a real sink adapter today; a "vector" option isn't
 * listed until the vector-sink ticket registers "chroma" there.
 *
 * Sources are named and ordered here for every page, the traceability
 * source first (ADR-0023 as amended). */
export const SOURCE_TYPES: { value: string; label: string; pathPlaceholder: string; pathExample: string }[] = [
  {
    value: "azure_devops",
    label: "Azure DevOps project",
    pathPlaceholder: "https://server/collection/project  (or fixture:/path/to/fixtures)",
    pathExample:
      "A project URL that machine can reach, e.g. https://server/collection/project (the sample in Docker: fixture:/app/sample/azure_devops)",
  },
  {
    value: "docx",
    label: "Word documents",
    pathPlaceholder: "/path/to/folder",
    pathExample: "A folder there (in Docker, inside the container), e.g. /app/sample/sample_specs",
  },
  {
    value: "obsidian",
    label: "Obsidian vault",
    pathPlaceholder: "/path/to/vault",
    pathExample: "A folder there (in Docker, inside the container), e.g. /app/sample/vault",
  },
];
export const SINK_OPTIONS: { value: string; label: string }[] = [{ value: "neo4j", label: "Knowledge graph (Neo4j)" }];

export function sourceLabel(sourceType: string): string {
  return SOURCE_TYPES.find((s) => s.value === sourceType)?.label ?? sourceType;
}

/** Where the Docker backend can read folders (GET /runtime, #139), or null
 * outside Docker. */
type Docker = Pick<DockerRuntime, "sources_path" | "sources_host" | "sources_setting" | "sample_path"> | null;

/** Mirrors the backend's FOLDER_SOURCES (app/pipeline/registry.py). */
const FOLDER_PLACEHOLDERS: Record<string, string> = { docx: "my-specs", obsidian: "my-vault" };
const SAMPLE_FOLDERS: Record<string, string> = { docx: "sample_specs", obsidian: "vault" };

export function sourcePathPlaceholder(sourceType: string, docker: Docker = null): string {
  const folder = FOLDER_PLACEHOLDERS[sourceType];
  if (docker?.sources_path && folder) return `${docker.sources_path}/${folder}`;
  return SOURCE_TYPES.find((s) => s.value === sourceType)?.pathPlaceholder ?? "/path/to/vault-or-folder";
}

/** The line under the Path field (#77): the backend reads the path, not the
 * browser, so it names the machine the path is resolved on. In Docker it
 * says where on the host to put a folder and how to enter it (#139). */
export function sourcePathHint(sourceType: string, docker: Docker = null): string {
  const sample = SAMPLE_FOLDERS[sourceType];
  if (docker && sample) {
    const sampleAt = docker.sample_path ? ` The sample is at ${docker.sample_path}/${sample}.` : "";
    if (!docker.sources_path) {
      return `Knotlore runs in Docker and sees only its own volumes: mount the folder into the backend container.${sampleAt}`;
    }
    const host = docker.sources_host ? ` (now ${docker.sources_host})` : "";
    return (
      `Knotlore runs in Docker: put the folder under ${docker.sources_setting} on the host${host} ` +
      `and enter it as ${docker.sources_path}/<name>.${sampleAt}`
    );
  }
  const example = SOURCE_TYPES.find((s) => s.value === sourceType)?.pathExample;
  return ["Resolved on the machine running Knotlore.", example].filter(Boolean).join(" ");
}

/** A source path as a list shows it (#78): the `fixture:` scheme (ADR-0037)
 * becomes a "sample data" label instead. */
export function displaySourcePath(sourcePath: string): { path: string; sample: boolean } {
  const sample = sourcePath.startsWith("fixture:");
  return { path: sample ? sourcePath.slice("fixture:".length) : sourcePath, sample };
}

/** The file type a one-off preview sample of this source type is (#11);
 * `null` when previews take fixtures only, as for a tracker project. */
export function sampleFileExtension(sourceType: string): string | null {
  return ({ docx: ".docx", obsidian: ".md" } as Record<string, string>)[sourceType] ?? null;
}

export function sinkLabel(sinks: string[]): string {
  return sinks.map((s) => SINK_OPTIONS.find((o) => o.value === s)?.label ?? s).join(", ") || "—";
}

/** Resolves an instance's "config in use" (spec §9) — the config_id of its
 * most recent job — to that config's title. `configId` is `null` for an
 * instance with no runs yet. */
export function configTitle(configs: { id: string; title: string }[], configId: string | null): string {
  if (!configId) return "No runs yet";
  return configs.find((c) => c.id === configId)?.title ?? configId;
}

/** Where a source's documents are, as pages show it. An upload source's folder
 * is the server's business (#212). */
export function sourcePlace(source: { source_path: string; uploads?: boolean }): { path: string; sample: boolean } {
  return source.uploads ? { path: "Uploaded files", sample: false } : displaySourcePath(source.source_path);
}
