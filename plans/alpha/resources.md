# F05 · Local reservations

A trusted coordinator or standalone operation owns a [Budget](../../tools/factory/resources.py) in a private POSIX directory on a local filesystem with reliable SQLite locks. Use an absolute path outside the checkout, runner and rollback domain. Assume trusted ancestors. Enroll once with `initialize()`. Missing or uncertain state blocks admission. Replace a lost ledger only through operator reconciliation of all live work, external effects and pending charges.

## Accounting contract

Use globally unique installation IDs for organization, project, actor, provider, run and optional Job. Use a distinct provider ID for offline work. A run binds exactly one such tuple. Configure `Account` once with `configure(account, caps)`. Keys are the scope names from `account.keys()` and each value is a `Resources` ceiling. Repeating an identical configuration leaves existing balances intact. A conflicting limit or a different identity for a known run is rejected. Only the host configures accounts.

| Resource | Accounting |
| --- | --- |
| cost_microusd, cpu_ms, wall_ms | Cumulative. Round usage up and include failed, repaired, retried and discarded work. |
| memory_bytes, disk_bytes, processes, workers | Simultaneous capacity. Include descendants and scratch space. Retire or move artifacts to separately charged storage before release. |

1. Reserve a fresh attempt or direct request with `reserve(request, account, maximum)`. Admission consumes all seven dimensions from every applicable scope in one immediate transaction. A duplicate cannot dispatch. No zero value means unlimited. Persist the identifier in trusted scheduling state before launch.
2. Use `outstanding(after)` to reconcile unfinished requests in pages of 256 IDs. Restart from the beginning under an admission barrier. A committed reservation can outlive an unstarted worker. Never assume a crash, cancellation, missing price or timeout means free work. Any request with a recorded overrun remains in `outstanding()` pagination even after a prior receipt.
3. With confirmed teardown and complete metering call `settle(request, receipt, actual, retired=True)`. An identical replay returns false. Receipts are globally unique. Exceeded usage latches a durable suspension of new admission. All later settlement retries on that request raise `PermissionError('suspended')`, including lower usage or original receipts. Other existing holds may still settle. Leave all unresolved usage held and require operator review.
4. `balances(account)` reports available capacity by scope. A snapshot cannot authorize another request.
5. `Budget.settled(request)` returns true only when a durable hold has a matching globally unique receipt and no corresponding breach. The host is responsible for an authentic durable ledger. No scan occurs. A trusted budget alternative must explicitly provide the `settled` method. A missing method fails closed on resume, restore and expiry.

This layer enforces aggregate admission. It requires the runner to police actual CPU, elapsed time, process, memory and disk bounds throughout execution. Reject any unsupported execution profile. The inference mediator must enforce a verified provider limit before transmission. For a queued call F15 must allocate within the existing hold. Do not debit the same work twice.

## Local evidence

On the [baseline host](baseline.md), 30 concurrent applicants from distinct projects and actors shared a single organization allowance. Exactly one full-size reservation committed. Reopening retained the hold. Tests checked a retained uncertain charge, discarded work, cumulative costs after settlement, duplicate receipts, omitted Jobs, changed caps, mixed account identities and suspension after an overrun. A separate race admitted exactly four of sixteen applicants with funds for four. All checks used temporary ledgers.

For 100 sequential reservation and settlement pairs, Python 3.15.2 measured median 28.14 ms and p95 39.31 ms. System Python 3.9.6 measured 4.97 and 8.00 ms. Both used full synchronization with one commit per transition. The resulting files each occupied 40,960 logical bytes. These are local measurements with different SQLite builds. Keep durable writes off the terminal event loop.
