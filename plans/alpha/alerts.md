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
