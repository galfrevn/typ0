# Development Evidence Report G00

## Scope reviewed
Reviewed `profileextended.py` and `notices.py`. The profile exercises explicit `/control:alerts` actions through a PTY including review, enable, check, repeated enable, negative checks, denial, evidence change, revoke, and purge.

## Observed test evidence
The expanded installed profile test passed once on arm64 macOS. It reported 16 timed actions.

- Review latency 132.516 ms
- Aggregate action latency 2.073066 s
- Maximum action latency 134.568 ms
- Wall time 2.111198 s
- Positive notices 2 for the same input checked twice
- Negative checks 3
- Denials 1
- Lifecycle checks 6

These measurements cover explicit terminal actions. Helper latency includes terminal overhead. User time is outside this measurement.

## Checks exercised
The run covered review-before-enable gating, repeated enable handling, duplicate positive checks, near, alias, and menu negatives, denial when the warn grant is absent, review required after fact evidence changes, revoke behavior, purge behavior, and post-revoke and post-purge checks.

## Limitations
- Single passing run on one platform and environment.
- Synthetic fixtures, pre-seeded capture state, and pre-issued grants.
- Timing includes PTY and terminal overhead. Human interaction time is outside this measurement.
- Production security, concurrency behavior, crash durability, upgrade behavior, and filesystem race resistance remain unestablished.
- No user study, comprehension assessment, historical efficacy measurement, or inference savings measurement was performed.
- No claim is made about automatic learning.

## Risks
- Timing results may vary with host load and terminal implementation.
- The denial path is tested only for missing warn authorization.
- SQLite and local filesystem assumptions remain deployment-sensitive.
- A single pass provides regression evidence for this case. Broad reliability proof remains outside this evidence.

## Save a correction from a clean installation

1. Use `low administer` for `init-capture` and for private alerts-only host configuration. Each action and each warning requires a separate grant.

1. Build evidence digests with SHA-256 over exactly eight fields in this order `notices-evidence-v1`, `project`, `actor`, `reference`, `before`, `after`, `visibility`, `contract version`. Encode each field as an 8-byte big endian length followed by the actual bytes. Use ASCII for text fields.

1. For FACT identity use the `reference` literal `correction` in the form `corr-` followed by 64 lowercase hex digest. Use the actual FACT as the reference to derive the `high note` digest.

1. Run `/control:alerts note FACT`. The `note` action requires a preattested explicit correction under `alerts_evidence`, a `high note` grant, and separate `low observe` and `low persist` grants. The stored correction expires at the earliest of those three expirations. The `note` action never enables alerts.

1. Run `/control:alerts review FACT`.

1. Run `/control:alerts enable FACT`.

1. Run `/control:alerts check FACT DIFF`.

1. Run `/control:alerts revoke FACT`.

1. Run `/control:alerts purge FACT`. Purge tombstones the record. The host separately retires private config evidence.

## Find a correction

Run `/control:alerts available` to see up to 12 unsaved corrections among the first 32 distinct correction IDs in this project's actor-specific list grants. Use `/control:alerts available 1` through `/control:alerts available 342` for explicit one-based non-overlapping page groups of 12 candidate slots before filtering in grant order. An empty group may have later entries. Unauthorized, expired, or withdrawn candidates reveal no IDs.

To save, copy the entire `note corr-...` after `/control:alerts `. List, note, observe, and persist are separate and explicit. Saving rechecks `note`, `observe` and `persist`. Expiry is the earliest matching live time of those three. Saving never activates an alert or execution.

## Browsing saved alerts

Run `/control:alerts list` for a bounded summary of the first 128 storage rows. Add N from 1 to 512 for an explicit group. A group contains eight distinct reference IDs in first seen order from actor and project high list grants. Stale or hidden slots count toward the group but cannot display. Only live matching authorized rows appear, ordered by ID within the group. An empty group does not imply later groups are empty. `available N` is separate for unsaved corrections.
