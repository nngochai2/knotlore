# 0051 — Word documents can be uploaded from the browser

## Status
Accepted (2027-01-01), on [#210](https://github.com/nngochai2/knotlore/issues/210) and [#212](https://github.com/nngochai2/knotlore/issues/212). Amends [ADR-0032](0032-trusted-network-deployment-localhost-default.md), [ADR-0008](0008-doc-removal-triggers-cleanup.md) and [ADR-0025](0025-instance-catalog-concept.md).

## Context
Knotlore runs as a shared team server, but documents could only be added on the server itself. The maintainer decided (2026-12-31) that anyone who can open Knotlore may add, replace and remove Word files, that removed and replaced files are kept for 30 days, and that uploads are read straight away.

## Decision

### The source
An **upload source** is a Word Instance whose folder Knotlore makes in its data folder, `uploads/<instance id>/`. That it is one is stored (`upload_sources`), not judged from the path. To the pipeline it is an ordinary Word folder. Folders mounted at `/sources` stay read-only. Temporary files (`uploads-staging/`) and removed ones (`uploads-removed/`) lie outside every source folder. No other source may read inside these three, or a folder that holds them.

### Lost files are not removals
The records say which files should be there. Before a run, by the server or `cli.py`, they are compared with the folder: if a file is missing the run fails (`files_missing`), names it and removes nothing. Only a person's removal takes a document out of the graph, so a run of an upload source with no files left may empty it (`EmptySourceError`, ADR-0008, is for mounted folders). A `.docx` put directly in the folder by hand, with a safe and unused name, is taken in; anything else there is never read.

Each change is recorded before a file moves, and a starting server finishes what was left half done. The copy to be kept is made before the file in use is replaced or deleted.

### When runs happen
A run starts once no upload has arrived for 2 seconds, or 60 seconds after the first unread change, with the rules of the source's last run as saved now. Changes made during a run get one more run after it. A cancelled run isn't started again either, but what changed while it ran is. A failed run isn't started again until another change or a restart. A source that has never run waits for someone to choose its rules.

### Names and identity
A name is normalised to NFC, its extension stored in lower case, and refused, never rewritten, if it isn't safe on Linux and Windows. Names equal but for letter case are one file. Replacing, restoring, or uploading a removed name again keeps the stored spelling, so the document keeps its id (ADR-0044).

### Keeping and deleting
Removed and replaced files are kept 30 days, then deleted. Deleting a source sets its folder aside, names intact, for the same time; the server's operator can copy it, but the UI can't restore it. The graph is not touched, as before (ADR-0025). The log of changes keeps times, names and addresses for 90 days; the API gives out no addresses.

A requirement with a manual link is not deleted on removal: its node stays and the link is flagged orphaned, until the file is restored.

### Safety without a login
The body of the request is the file, so its size is checked as it arrives. A file is kept only if its content is a Word document, with limits on what it unpacks to. Requests that change uploaded files need an `X-Knotlore-Request` header, which another website can't send without a CORS preflight that is never answered.

## Consequences
- The web UI can now change stored files, which ADR-0032 didn't foresee. [SECURITY.md](../../SECURITY.md) says what that exposes.
- Uploads live in the data volume, so `docker compose down -v` deletes them.
- Older endpoints are unchanged: requiring the header on all of them would break scripts, and is its own decision.
- `cli.py` can't share the server's lock, so run it on an upload source with the server stopped.

## Amendment (2027-01-01, #213): sources nobody ran

Add source makes the upload source at the first file, before any rules exist, so one that is abandoned has to be cleared away. A source is removed only if **all** of these hold:

- Add source made it (`remove_if_unrun` on `POST /instances`). One made through the API, or before this, never is.
- It has never run. The first job clears the mark for good, whatever the job comes to, and so does a run by `cli.py`, which records no job.
- Nothing was done with it for `KNOTLORE_UPLOAD_UNRUN_DAYS` (30): no upload, removal or restore, and no rules suggested from its folder or tried on it. Saving rules names no source; the preview that follows a save is what counts. The time of the last activity is stored, and one without it is never removed.
- No upload is arriving.

It is removed as a deleted source is: its files are set aside for 30 days, and the graph is not touched. The server looks at startup and hourly, and looks again at each condition, on its event loop, right before removing. The page says the date beforehand, and whoever still has the source open is told what happened and that the server's operator can recover the files.
