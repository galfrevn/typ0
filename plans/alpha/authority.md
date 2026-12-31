# F14 · Offline authority and recovery

The trusted installation owns one [authority database](../../tools/factory/authority.py) per project, outside the checkout, application snapshots, runner and backup restore path. It holds the current coordinator identity and epoch, fingerprints of issued grants, revocations and deletion obligations. It needs no queue, model or server.

## Trust boundary

Use a local POSIX filesystem with SQLite locking, a trusted clock and an absolute file path in a dedicated owner-only directory with trusted ancestors. Keep this path inaccessible to workers, connectors, old controllers and application restore code. Only the operator's trusted authority process or local user may open the database. Do not expose its methods directly to clients. Reject unsupported platforms, an unavailable authority, an uncertain clock or any storage failure. The base agent remains usable independently.

The caller authenticates the actor, resolves the installation and checks effective policy as specified in [C03](policy.md). The operator alone can enroll an installation, issue grants, withdraw consent or transfer control. Pass the verified coordinator identity from the authenticated channel and the epoch attached to the action. They must match the live database. Never copy the current identity or epoch onto an old action.

## Normal operation

1. Bind `Authority(path, project_id)` to the preconfigured installation. Call `initialize(owner)` once for a new project. Initial epoch is 1. Reopening never creates a database. `state()` returns owner, epoch and active flag for inspection.
2. After an explicit permission decision call `issue(owner, epoch, grant)`. Store the original bounded grant in the protected decision record. The authority stores its exact fingerprint. IDs cannot be reused, including after transfer. Issuance by itself performs no work.
3. At the point of dispatch use `with authority.guard(owner, epoch, grant, scope, limits):` for every new lease, execution, inference request, accepted result and publication. Pass additional required grants as trailing `(grant, scope, limits)` triples in the same call. Include current source permissions when using derivatives. The host derives the complete bounded dependency list, independent of the candidate. The context checks C03 and serializes the final dispatch against withdrawal. Keep it short. Prepare the request and durable intent first, hand off the effect while guarded and wait for completion outside the lock. A delayed consumer must guard again. F05 owns reservations and the caller handles uncertain outcomes and idempotency.
4. Call `revoke(grant_id)` to permanently invalidate a grant, including an out-of-order grant. Revoking persistence also fences the retained object revision. Use `erase(object_id, revision)` for other deletion obligations, including expired data. Only cleanup can act on an erased revision. Both operations are idempotent and remain available while suspended. Stop and reconcile in-flight work. An operation already dispatched may have taken effect. Reject later actions and results relying on withdrawn permissions.
5. L01 enforces actual retention deadlines and removes data, derivatives and replicas. Track obligations even after deletion to protect future restores. Page through `deletions(after)` in ascending sequence, up to 256 rows of sequence, object ID and revision per call. Advance only after applying each row. The trusted authority retains opaque identifiers, so keep them free of customer content.

## Handoff and restoration

Suspend **before** replacing any state. An authenticated operator calls `suspend(owner, epoch)`. This durable barrier rejects all guarded effects and issuance, including by the prior owner. A crash leaves the barrier in place.

1. Stop admissions, withdraw leases, retire the old controller, destroy attempt environments and invalidate temporary credentials. Require positive proof of retirement. A network timeout gives no such proof.
2. Reconcile commitments, provider receipts, deliveries and any outstanding external effects using independent records. Restore application data in quarantine, invalidate old approvals, and replay the entire deletion log from cursor zero. Recheck expired permissions and dependent data before exposing restored objects.
3. Record retirement and reconciliation evidence in the operator audit. Only the trusted operator may call `transfer(owner, epoch, successor, retired=True, reconciled=True, cleaned_through=cursor)` with those verified results. If a new deletion arrived, apply it and retry with the new cursor. No unresolved effect or unverified retirement permits transfer. The method checks the suspended epoch, advances it atomically and returns the new epoch. A restore to the same coordinator also requires rotation and fresh authorization.
4. Reissue only explicitly approved permissions. An old grant fails even if an earlier backup contains a copy. Old owners cannot reconnect under their previous epoch. The new owner must still verify live policy, exact object revisions and assignment generations.

If the authority itself is missing or suspected of rollback, keep execution, spending, publication and data access suspended. Recover from a trusted independent source, reconcile revocations and deletions and obtain explicit operator reauthorization. Never run enrollment as a fallback. Local SQLite cannot detect an operator replacing its own trusted database with an old copy.
