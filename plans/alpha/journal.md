# F01 Operator Guide

## Scope and boundaries

F01 provides a local SQLite journal with schema version 1 and an optional version 2 index. It validates project ids, absolute paths, private files and directories, regular files, single links, and owner match. It rejects symlinked or shared parents.

Initialization creates the database exclusively at mode 0600. Opening checks version, project row, and file safety. Append validates the event, sequence, expected predecessor, records, and intent, then commits atomically. Duplicate identical requests return False. Conflicting requests raise. Gated event types and intent-carrying events are blocked while any intent lacks a receipt.

Replay returns up to 128 events after a sequence cursor. Pending lists up to 128 unresolved intents. Reconcile records a receipt once, rejecting duplicates and conflicting re-reconciles. There is no measured performance claim.

## Recovery procedure for incomplete initialization or failed migration

Never delete or overwrite any file. Hold the exclusive operator lock before diagnosis or recovery.

1. Under the lock, inspect the database, its parent, and any `.bak`. Stop if ownership, mode, link count, or regularity is wrong.
2. For failed migration leaving a partial `.bak`, move the partial `.bak` aside to a uniquely named path in the same directory. Do not remove it. Determine whether the migration committed by checking `PRAGMA user_version`. If still 1 with intact schema, rerun migration. If integrity is uncertain, keep the original and backup untouched for inspection.
3. For incomplete initialization, confirm the file is fresh, meaning no `meta` row, no events, no intents, and schema artifacts consistent with a single interrupted creation. Only if provably fresh may you re-run initialization after moving the original aside under a unique name. Otherwise stop and preserve.

No recovery step assumes network, secrets, or unreported results.

The events_by_lease optional partial index exists only for a newly initialized journal and is on (kind,sid,seq) matching job requests with the attempt.leased marker. Existing v1 and v2 files including migrations stay unchanged with respect to this index and use the same query and exact event validation, potentially slower.
