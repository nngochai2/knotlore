/** Labels for the Rules form's fields (#78). The backend's config schemas
 * carry no property `title`s, so react-jsonschema-form would print raw keys
 * ("ca_bundle"). Titles are display-only; one the backend sends wins. */
import type { JsonSchema } from "@/lib/rule-rail";

const TITLES: Record<string, string> = {
  // Azure DevOps
  area_paths: "Area paths",
  wiql_where: "WIQL filter",
  auth: "Authentication",
  pat_env: "Token environment variable",
  username_env: "Username environment variable",
  password_env: "Password environment variable",
  scheme: "Scheme",
  ca_bundle: "CA bundle",
  verify_tls: "Verify TLS",
  fields: "Work item fields",
  description: "Description",
  acceptance_criteria: "Acceptance criteria",
  estimate: "Estimate",
  requirement_id: "Requirement ID",
  format: "ID format",
  code_roots: "Code roots",
  prefixes: "Path prefixes",
  diff_code_root: "Code root for diffs",
  diff_globs: "Diff file patterns",
  max_attachment_bytes: "Max attachment size (bytes)",
  // Word specs
  name: "Name",
  node_label: "Node label",
  id_pattern: "ID pattern",
  id_flags: "ID pattern flags",
  id_format: "ID format",
  title_from: "Title source",
  category_signals: "Category signals",
  named_extractions: "Named extractions",
  id: "Rule ID",
  pattern: "Pattern",
  flags: "Regex flags",
  group: "Capture group",
  transform: "Transform",
  filter: "Filter",
  deduplicate: "Remove duplicates",
  sort: "Sort values",
  context: "Context",
  include_paragraphs: "Include paragraphs",
  include_non_br_tables: "Include non-requirement tables",
  prose_extraction: "Prose extraction (LLM)",
  enabled: "Enabled",
  target_entity_types: "Target entity types",
  target_relationship_types: "Target relationship types",
  // Obsidian
  include_folders: "Folders to include",
  tags_folder: "Tags folder",
  main_folder: "Main folder",
  subfolder_type_map: "Types by subfolder",
  type_signals: "Type signals",
  rel_keywords: "Relationship keywords",
  frontmatter: "Frontmatter",
  type_key: "Type property",
  type_map: "Type values",
  property_keys: "Properties to keep",
};

/** Either-or branches (`auth`), named by a property only that branch has;
 * without a title the form calls them "option 1" and "option 2". */
const BRANCH_TITLES: Record<string, string> = {
  pat_env: "Access token",
  username_env: "Username and password",
};

function withBranchTitle(branch: JsonSchema): JsonSchema {
  const key = Object.keys(branch.properties ?? {}).find((k) => k in BRANCH_TITLES);
  const titled = withFieldTitles(branch);
  return key && titled.title === undefined ? { ...titled, title: BRANCH_TITLES[key] } : titled;
}

export function withFieldTitles(schema: JsonSchema): JsonSchema {
  const titled: JsonSchema = { ...schema };
  if (schema.properties) {
    titled.properties = Object.fromEntries(
      Object.entries(schema.properties).map(([key, property]) => {
        const node = withFieldTitles(property);
        const title = node.title ?? TITLES[key];
        return [key, title === undefined ? node : { ...node, title }];
      }),
    );
  }
  if (schema.items) titled.items = withFieldTitles(schema.items);
  if (Array.isArray(schema.oneOf)) titled.oneOf = (schema.oneOf as JsonSchema[]).map(withBranchTitle);
  return titled;
}
