# 0048 — The Git history source: how it reads commits, names them and links them

## Status
Accepted (2026-12-28), on [#173](https://github.com/nngochai2/knotlore/issues/173).

Amends [ADR-0030](0030-traceability-sources-git-history-and-issue-tracker.md) (branch names, issue links) and [ADR-0044](0044-per-instance-source-keys.md) (Git ids use a source key).

## Context
[#30](https://github.com/nngochai2/knotlore/issues/30) dates from before the Azure DevOps adapter, the traceability types ([ADR-0036](0036-traceability-types-and-shared-entity-nodes.md)), source keys (ADR-0044) and the Docker image. Git history is the first work for v0.3.

The behaviour of Git that this ADR relies on was tried on throwaway repositories with Git 2.39.5 (Debian 12), 2.43.0 and 2.47.3 (Debian 13, what the backend image would install). All three agreed. The results are listed at the end.

## Decided on review
The maintainer approved this on 2026-12-28, including:

- Changing `ref`, `since` or `max_commits` doesn't read commits again (section 1).
- Branch keys come from the branch name only, and the content hash is more than the SHA.
- 10,000 commits and 200 files per commit are the defaults, both settings.
- The `ref` setting, refusing partial clones and warnings for a whole run are accepted, though #173 didn't ask for them.
- Slow graph writes are [#191](https://github.com/nngochai2/knotlore/issues/191), to be fixed before v0.3 ships.

## Decision

The source type is `git`. It reads a local clone or a bare repository, never writes to it and never uses the network. It needs no new entity or relationship type: `COMMIT`, `SOURCE_FILE` and `CHANGES` as they are.

### 1. One document per commit
Each commit is a document that owns its `COMMIT` node and that commit's `CHANGES` edges.

**The content hash is not the SHA alone.** A commit never changes, but two things this ADR derives from the rest of the repository do:
- a shallow clone's oldest commits gain a parent, and so a different file list, after `git fetch --unshallow`;
- a commit gains a branch key (section 4) when a later run sees the merge that brought it in, for example after the checked-out branch changes.

So the hash is the SHA, followed by a digest of those derived values when there are any.

The config is covered by the **config fingerprint** of [#172](https://github.com/nngochai2/knotlore/issues/172) (ADR-0020's amendment), without which an edited `issue_keys` pattern would never reach commits already read. It is the parsed config without its `name`, plus the adapter's `parser_version`.

**`ref`, `since` and `max_commits` are left out of it too.** They decide which commits are in the graph, never what one says, so changing one touches only the commits that enter or leave the range. #172 has no way to leave a setting out, so [#30](https://github.com/nngochai2/knotlore/issues/30) adds one. Every commit in range is still read again when another setting changes, when a release raises `parser_version`, and when a release adds a setting. The cost is under Consequences.

### 2. Repository identity: the source key
A Git Instance stores a source key as folder sources do (ADR-0044), so moving the clone and changing the Instance's path keeps every id.

- `doc_id` is `sha1(key + "\0" + SHA)` and the node id derives from `doc_id` and the SHA, truncated as today.
- A document's label is for people (`1a2b3c4d5e6f Fix invoice rounding`), so `SourceDoc` gains an optional `id_name` (here the full SHA), used wherever a key is applied to the label today.
- **Two sources on two clones** of one repository have two keys, so each commit is two `COMMIT` nodes. They share `SOURCE_FILE` nodes if their code root names match. The knowledge MCP lists both.
- **Two sources on the same folder** share a key and so share nodes, as two Obsidian sources do. If their `ref` or `since` differ, one removes commits the other still lists. Use one source per repository.
- `split-ids` never applies: no `git` Instance existed before keys.

The full SHA is kept as `native_id`, so a later Azure DevOps link to a Git commit can join on it at query time. Nothing here depends on such a link knowing the source key.

### 3. Issue keys are properties, joined at query time
The adapter writes `issue_keys` on the `COMMIT` and no `REFERENCES` edge, as ADR-0036 does for `requirement_ids`. It works whether the tracker is ingested first, later or never, and needs no placeholder `ISSUE` node.

- The config lists patterns, since one repository often has more than one style. A key is the whole match, or `format` applied as for requirement IDs, then upper-cased.
- Text that the requirement pattern matches is not also an issue key.
- **`AB#123` is Azure DevOps work item 123.** It is Azure's own notation. The knowledge MCP joins it to every `ISSUE` with `tracker: azure-devops` and `work_item_id: 123`. Work item ids are unique in a collection, not across collections, so it lists each match. A team whose commits write `#123` for work items sets `format: 'AB#{}'` on that pattern.
- Any other key stays unresolved until an adapter for its tracker exists.
- Pull request numbers are not issue keys. Before matching, the adapter drops `Merge pull request #12`, `(pull request #12)` and a trailing ` (#12)` on the subject, which squash merges add.

### 4. Branch keys come from merge commits
Git records no branch on a commit. What survives is the subject of a merge commit, and only these forms are read:

| Subject | Branch |
|---|---|
| `Merge branch 'B'`, with or without `of <url>` and `into T` | `B` |
| `Merge remote-tracking branch 'origin/B'` | `B` |
| `Merge pull request #12 from owner/B` | `B` |

- **Only the source branch is read**, never the `into` part or the rest of the message. In `Merge branch 'main' into feature/ABC-2` the commits brought in are `main`'s; reading the whole subject would give every one of them `ABC-2`. This is narrower than #173's recommendation. The merge commit's own message is still matched in full, for itself.
- The commits **brought in** are those reachable from the merge's second parent and not from its first. They are computed on the whole history `ref` reaches, before `since` and the cap.
- **The innermost keyed merge wins.** A merge adds no key to a commit that already has one from a merge in its own history. So a feature merged into an epic branch keeps the feature's key.
- Requirement IDs in a branch name are read the same way.
- They are stored apart from the message's keys, each with the merge it came from.
- `branch_names: false` turns this off.

**What gets no branch key:** squash merges, rebases and fast-forwards leave no merge commit. Octopus merges don't say which parent is which branch. Azure DevOps's `Merged PR 12: title` names no branch. A branch stacked on another and merged first gives its key to the other's commits.

### 5. File identity
`SOURCE_FILE` is identified as in ADR-0037: code root name plus path, compared without case. The same function computes it, so a Git source and an Azure DevOps source using one code root name share file nodes.

`code_roots` has the Azure DevOps shape. `prefixes` are folders in the repository, `''` (the default) being all of it, and the longest match wins. The path below the prefix must be the path below the matching TFVC folder. A file outside every prefix is not linked.

- **Two paths that differ only by case** are one node, as ADR-0037 already decides. The last write sets how it is spelled. In one commit they make one edge.
- A rename links the new path, with `renamed_from`. A rename that takes a file out of every code root is a delete; into one, an add.
- Submodule entries are skipped. A path that isn't UTF-8 has its other bytes written as `\xNN`, not dropped or replaced by one character, which could join two files.

### 6. How much history
What `ref` (default `HEAD`) reaches: that is the history a clone's user sees, and it needs no setting. Two limits cut it, since old history adds little and each commit costs time to write:
- `since`: commits with an earlier committer date are left out. The adapter filters the full list itself, because `git rev-list --since` stops at the first older commit and a skewed clock then hides newer ones.
- `max_commits` (default 10,000): the newest by committer date. A run that reaches it says so.

A commit that leaves the range, because of the limits, a force-push, a rebase or another branch being checked out, is removed like any missing document. `ref` lets a user keep `origin/main` in the graph while working on a branch. Knotlore doesn't fetch: the user updates the clone.

### 7. Shallow clones
The adapter detects a shallow clone and reads its boundary commits.
- A boundary commit appears to have no parent, so to add every file. It gets its node and keys, and no `CHANGES` edges.
- **No branch keys at all.** Cut history can make old commits look brought in by a branch.
- The run says so, and that `git fetch --unshallow` fixes both.

### 8. Merges and very large commits
- A merge commit gets its node and keys, and no `CHANGES` edges. Its files are already linked from the commits it brought in, so a conflict resolution made only in the merge is not linked.
- A commit that changes more than `max_files_per_commit` files (default 200) gets its node and no `CHANGES` edges, with a warning. A reformat or a vendored library would otherwise link every requirement it cites to everything.

### 9. The `git` program, plumbing commands only
No Python dependency. The adapter runs `rev-parse`, `rev-list`, `diff-tree` and `config` (to read), and `git --version`. The four commands ignore nearly all of the display settings that change what `git log` prints and runs. Git 2.39 or later is required; the backend image adds the package ([#174](https://github.com/nngochai2/knotlore/issues/174)).

**Changed files are read in one `diff-tree --stdin` process, not one per commit.** For 10,000 commits that took 0.3 s against 17 s; the metadata took 0.1 s.

Renames are detected at 50% similarity with `-M50% -l1000`. The repository's own `diff.renameLimit` otherwise changes the result.

### 10. Safety: the repository is untrusted input
Its own config can name programs, and `git log` runs them: `gpg.program` on a signed commit with `log.showSignature`, a `textconv` driver with `-p`. Plumbing is not enough alone: plain `diff-tree` ran the `core.fsmonitor` program.

Every call gets:
- **Arguments:** `--no-pager --git-dir=<dir> -c safe.directory=<dir> -c core.fsmonitor=false -c core.hooksPath=/dev/null -c core.commitGraph=false -c protocol.allow=never -c advice.graftFileDeprecated=false`, and for `diff-tree`, `--no-ext-diff --no-textconv`.
- **Environment:** built from nothing, not inherited: `PATH`, `LC_ALL=C`, `HOME=/nonexistent`, `GIT_CONFIG_NOSYSTEM=1`, `GIT_CONFIG_GLOBAL=/dev/null`, `GIT_NO_REPLACE_OBJECTS=1`, `GIT_GRAFT_FILE=/dev/null`, `GIT_NO_LAZY_FETCH=1`, `GIT_ALLOW_PROTOCOL=` (none), `GIT_TERMINAL_PROMPT=0`, `GIT_OPTIONAL_LOCKS=0`.
- **Working directory:** an empty temporary folder.
- A time limit. `ref` is passed after `--end-of-options`, and only SHAs that Git returned are passed back to it.

Replace refs and grafts are ignored: they change what a SHA shows. The stored message is cut at 10,000 characters, and patterns are matched on that.

`--git-dir` is always explicit: `<folder>/.git`, or the folder itself for a bare repository. Without it Git searches upwards and can read a repository above the folder. It also means **Git's "dubious ownership" check does not apply**, so the list above is the protection. `-c safe.directory` covers that one directory in case a later Git checks it anyway.

Git follows a `.git` file or `objects/info/alternates` that points elsewhere on the machine. In Docker that can't leave the container.

**A partial clone is refused.** Rename detection needs file contents that it doesn't have, and fetching them runs whatever the repository's config names for its remote.

### 11. Failures remove nothing
`discover` raises `SourceUnavailableError` (#122), and so nothing is removed, when:
- the folder is missing (`SourceNotFoundError`), or isn't the root of a repository;
- a `.git` file points to a folder that isn't there, as a linked worktree or submodule does in Docker (the message says so);
- the clone is partial, `ref` doesn't exist or the repository has no commits;
- `git` is missing, too old, times out or exits with an error. Output is used only after a zero exit.

A run that finds no commits where the source had some still needs confirming (#139), which also covers a `since` that excludes everything.

### 12. Personal data
The author's name is stored, never an email address: a link to a file needs no address, and the graph is readable by anyone who can reach it (ADR-0032). Messages carry addresses too, in trailers such as `Co-authored-by:`, so every email address in a name, message or branch name is replaced with `[email]` before anything is stored or shown. The committer is not stored.

## Settled while building (#30)

Decided in [#204](https://github.com/nngochai2/knotlore/pull/204) and agreed on review:

- **"The innermost keyed merge wins" applies to issue keys and requirement IDs separately** (section 4). A commit with an issue key from an inner merge still gets a requirement ID that only an outer branch names.
- **`since` means 00:00 UTC on that date** (section 6).
- **The SHA counts towards the 72 characters** of a `COMMIT`'s name.
- **`git --version` runs too** (section 9), with the same arguments and environment, so that a Git older than 2.39 is refused (section 11).
- **Patterns have two time limits:** 5 s for one message or branch name, and 300 s for all of a run's. Python can't interrupt a regular expression, so matching runs in a process of its own. Going over either fails the run, names the commit and removes nothing.
- **Windows has been tried**, on review: the source read real and large repositories, and its tests ran there without Neo4j.

## Sample config

```yaml
name: Billing repository
code_roots:
  - name: billing             # the Azure DevOps source's name, to share file nodes
    prefixes: ['']            # folders in the repository; '' is all of it
ref: HEAD                     # default
since: '2025-01-01'           # default: no limit
max_commits: 10000            # default
max_files_per_commit: 200     # default
issue_keys:
  - pattern: '\b(?:ABC|OPS)-\d+\b'
    flags: IGNORECASE
  - pattern: '\bAB#\d+\b'
requirement_id:
  pattern: '\bBR[-\s]?(\d+)\b'
  flags: IGNORECASE
  format: 'BR{:02d}'
branch_names: true            # default
```

`name` and `code_roots` are required. Without `issue_keys` or `requirement_id` the source still records which commits changed which files.

## Nodes and edges

**`COMMIT`**, `origin: explicit`. Name: the first 12 characters of the SHA and the subject, cut at 72 characters.

| Property | Value |
|---|---|
| `vcs` | `git` |
| `native_id` | the full SHA |
| `repository` | the first code root's name |
| `author` | the author's name |
| `committed_at` | the committer date, ISO 8601 with its offset |
| `comment` | the message, addresses removed, cut at 10,000 characters |
| `issue_keys`, `requirement_ids` | from the message, sorted |
| `branch_issue_keys`, `branch_requirement_ids` | from branch names |
| `branch_issue_key_vias`, `branch_requirement_id_vias` | parallel to those lists: `merge <sha12> (<branch>)` |

No `project_url`: that stays an Azure DevOps property.

**`SOURCE_FILE`**: `code_root` and `path`, as today. Shared, owned by no document.

**`CHANGES`** (`COMMIT` → `SOURCE_FILE`), `origin: explicit`:

| Property | Value |
|---|---|
| `via` | `commit <sha12>` |
| `change` | `add`, `edit`, `delete` or `rename` |
| `raw_path` | the path in the repository, as Git has it |
| `renamed_from` | the old path, on a rename |

## Outside the adapter

- **Job warnings.** A warning lives on a document today, and unchanged documents are skipped, so "the cap was reached" and "this clone is shallow" would be shown once or never. `JobResult`, the Jobs API and the job page gain a list of run warnings, which an adapter fills ([#196](https://github.com/nngochai2/knotlore/issues/196)): its `run_warnings()` is asked right after `discover`, so the cap and the shallow clone are noted there.
- `SourceDoc.id_name` (section 2).
- `git` joins the folder sources, whose path can be changed, and is left out of `split-ids`.
- The knowledge MCP ([#175](https://github.com/nngochai2/knotlore/issues/175)) reads the branch properties and joins `AB#` keys.

## Consequences
- The Graph page draws no commit ↔ issue link for Git commits, as it draws none for requirements.
- A rebase gives new SHAs, so new nodes. A link a person deleted or added on an old commit doesn't move to the new one.
- **Writing a long history to the graph is slow, and reading it again is slower.** The sink's lookups aren't indexed, so each document costs more as the graph grows. Through the real pipeline and Neo4j, with commits of three file links:

  | Commits | First run | Read again |
  |---|---|---|
  | 1,000 | 31 s | 33 s |
  | 2,000 | 57 s | 78 s |
  | 4,000 | 144 s | 229 s |

  Extrapolated to 10,000, that is about 10 minutes for a first run and 15 to 20 to read them again. A changed pattern, code root or file limit costs the second figure. An ordinary run, or a changed range, writes only what changed. Indexing is a sink change, [#191](https://github.com/nngochai2/knotlore/issues/191), to be fixed before v0.3 ships.
- Commits that cite no key link files to nothing else. #176 shows that share before a user adds the source.
- The backend run outside Docker needs `git` on `PATH`. macOS was not tried.

## Tried on throwaway repositories

| Claim | Result |
|---|---|
| A commit records its branch | No: tree, parents, author, committer, message |
| Merge subjects | The forms in section 4, plus `Merge branches 'a' and 'b'` for an octopus. Squash and fast-forward leave none |
| A back-merge's subject names the target | `Merge branch 'main' into feature/ABC-2` brought in only `main`'s commit |
| Nested merges | The inner merge lists first in topological order; the outer one brings in its commits again |
| `diff-tree` on a merge | Prints nothing |
| Rename by case alone | `R100 Foo.cs foo.cs` |
| Shallow boundary commit | No parent; lists every file. After unshallowing, same SHA, one parent, one file |
| Brought-in set in a shallow clone | Included a commit from before the branch point |
| `--since` with a skewed clock | Missed a newer commit behind an older one |
| Programs in the repository's config | `git log` ran `gpg.program`; `-p` ran `textconv`; plain `diff-tree` ran `fsmonitor`. The hardened calls ran none and left the repository's files untouched |
| Replace refs and grafts | Changed message and parents; ignored with the environment above |
| Partial clone | Plain rename detection ran the configured `uploadpack`; hardened it failed without running it |
| `log.showRoot`, `diff.renameLimit` | The first hid a root commit's files from `log`, not from `diff-tree --root`. The second changed `diff-tree` until `-l` was given |
| A subfolder given as the repository | `git -C` read the parent; `--git-dir` refused |
| Ownership | Other user, read-only mount: `git -C` refused; `--git-dir` read it |
| A worktree whose target is gone | `not a git repository` |

GitHub's pull request subject is the one in this repository's log. Azure DevOps's was not tried.
