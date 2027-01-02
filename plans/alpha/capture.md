# Operational contract

Capture uses host `Effect` objects only. `remember` accepts exact `Effect` instances for accepted or corrected effects, routes withdrawn effects to withdrawal, and rejects malformed accepted samples. It stores only identifiers, actor, expiry, kind and sample identity. No private material is persisted.

Withdrawal authority is separate from and earlier than any new consent. `withdraw` purges by ID without actor authorization and writes tombstones in the same transaction. New capture and derivation consult the live tomb ledger before insert and must not restore tombstoned identifiers.

`Capture.withdraw(ids, guard=...)` is an optional operational path for explicit terminal forget and purge. Grant is checked before any mutation and again before capture commit, the latter after reversible changes, and the result must be exactly `True`. The notices writer is held before the capture writer. The guard must be prompt and side effect free with no nested writes. The two databases commit separately with capture tombstones first. On failure stale notice cleanup may occur. Deleted data is not recoverable. Unguarded independent withdrawals of revoked consent remain unchanged.
