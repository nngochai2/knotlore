/** Plain names for the graph's entity and relationship types, as the preview
 * and the Ingest wizard show them (#155): `BUSINESS_TERM` is "Business term",
 * `DEPENDS_ON` is "depends on". The config schemas name them the same way
 * (`app/pipeline/value_names.py`); a test holds the two together. */

export function entityTypeName(type: string): string {
  const words = type.replace(/_/g, " ").toLowerCase();
  return words.charAt(0).toUpperCase() + words.slice(1);
}

export function relationshipTypeName(type: string): string {
  return type.replace(/_/g, " ").toLowerCase();
}
