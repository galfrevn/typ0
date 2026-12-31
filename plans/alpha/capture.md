# Operational contract

Capture uses host `Effect` objects only. `remember` accepts exact `Effect` instances for accepted or corrected effects, routes withdrawn effects to withdrawal, and rejects malformed accepted samples. It stores only identifiers, actor, expiry, kind and sample identity. No private material is persisted.

Withdrawal authority is separate from and earlier than any new consent. `withdraw` purges by ID without actor authorization and writes tombstones in the same transaction. New capture and derivation consult the live tomb ledger before insert and must not restore tombstoned identifiers.
