# 0020 — Model/prompt version tracked alongside content_hash; a bump forces re-extraction

## Status
Accepted

## Context
§6.1's "incremental by default" invariant skips a document when its `content_hash` is unchanged from the last run — correct for deterministic regex extraction, where identical input always yields identical output. ADR-0018's LLM path breaks that assumption: the *document* can be byte-identical while the *output* changes anyway, because the configured model was upgraded or the prose-extraction prompt template was edited. Left untracked, stale LLM-derived extractions from an old model/prompt would sit silently in the graph next to freshly-produced ones from docs that happened to get touched for unrelated reasons — inconsistent and hard to trust.

## Decision
Track a `prompt_version` (bumped whenever the prose-extraction prompt template changes) and the configured Ollama model name as part of what's compared per document, alongside `content_hash`. A change to either invalidates prior LLM-derived extractions for documents using that rule file's `prose_extraction` block, exactly the same way a content change does: `delete_non_curated_for_doc` then re-write. Curated edges remain immune (§6.2); tombstones remain honored (§6.4, ADR-0010) — this reuses the existing invariant machinery unmodified; it only adds a second trigger condition beside `content_hash`.

## Consequences
- SQLite's per-doc hash-tracking table (§3) needs to additionally record which `prompt_version`/model a document's current LLM-derived extractions came from — extends the existing table, not a new one.
- The existing "from-scratch rebuild via clearing the SQLite hash table" escape hatch (§6.1) still works unmodified as the blunt-force option covering this case too.
- This is a re-run *trigger* mechanism, not a claim that the LLM path is now deterministic — the same content+model+prompt combination can still produce slightly different output between runs. Quality/regression protection is ADR-0021's test gate, not this versioning mechanism.

## Amendment (#172): the config is compared too
After a config edit, a run still skipped every unchanged file, so the new rules never reached them. Each document's row now also records a **config fingerprint**, and a document whose fingerprint differs is read again the same way. It applies to every source, with or without prose extraction.

- **What it covers:** the parsed config, without the config's own `name`, and the adapter's `parser_version`. Comments, key order and a default written out change nothing. Switching an Instance to another config is compared like any edit.
- **Parser version:** a release that reads the same file and config differently raises its adapter's number, instead of salting content hashes as #157 did.
- **Upgrade:** rows from before have no fingerprint, so each Instance's next run reads every document again, once. With prose extraction that calls the model again. A release that adds a config setting does the same, because the parsed config gains a field.
- **Failed rewrites:** the fingerprint is cleared before a document is cleaned up and recorded after it is written. A rewrite that fails in between is retried even if the edit is undone.
- **Ignoring key order has a cost.** Two Obsidian settings break ties by order: which of two `type_signals` types wins an equal score, and which of two `rel_keywords` wins when one ends the other. Reordering only those doesn't re-read; editing anything else does.
- **Not only rules:** connection settings in an Azure DevOps config (`auth`, `ca_bundle`, `verify_tls`) are part of the parsed config, so changing one re-reads its work items too.
