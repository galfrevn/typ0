# C03 · Permission contract v1

The [policy check](../../tools/factory/policy.py) runs in the trusted host before every effect. It works offline, with or without a Job. It adds no code to the base executable.

## Who decides

The installation owner binds a globally unique project ID to an organization, canonical repository and trusted installation. The authenticated principal comes from the local operator session or the service identity layer. Resolve membership, applicable restrictions and the current policy outside the checkout. A client, model, hook, ticket, URL, event or imported recipe cannot issue grants. Denial, unresolved identity, conflicting policy or missing consent leaves the action without a grant. A project can further restrict access.

The controller checks permissions. An isolated worker receives only the selected input and bounded capability for its phase. The independent verifier controls the scenarios. Only the mediator holds model credentials and only the publisher holds destination credentials. A runner or connector authenticates as itself. A human decision from a connector requires independent verification of the human actor and question revision.

## Single-purpose grants

| Purpose | Permitted effect | Deny, for example |
| --- | --- | --- |
| `observe` | Read a selected correction or diff in memory | Save it as a training example |
| `persist` | Keep a sanitized object until its deadline | Extend retention on import or restart |
| `warn` | Display one reviewed read-only check | Edit the offending line |
| `propose` | Show a bounded candidate diff | Apply it to a copy |
| `edit_copy` | Modify selected paths in an isolated copy | Touch the checkout |
| `share` | Export approved material to an exact recipient | Include private examples or execution grants |
| `publish` | Deliver the exact verified tree to the approved target | Substitute a new base, selection or target |
| `review` | Record a product decision on exact fragments | Activate a rule from an approved patch |
| `delegate` | Admit a bounded job to the named coordinator | Send inputs to a model |
| `answer` | Resolve one live question | Expand write scope |
| `infer` | Request a bounded call through the mediator | Retry automatically or switch provider |
| `administer` | Change the selected project setting | Read another member's evidence |
| `purge` | Delete the named material and dependent copies | Restore an old authorization |

Combine checks when a workflow has multiple effects. For example, enabling a stored warning needs consent to observe the correction, retain the check and display that version. A new version needs its own decision. Offline model execution runs under the selected local runner policy. All external model calls, including free ones, require `infer` plus F10 and, when queued, F15. Ordinary CLI permissions remain independent.

## Enforcement

1. Build `Scope(project_id, actor, policy_ref, purpose, object_id, revision, destination)` from verified current state. IDs are opaque v1 identifiers. The positive revision fixes the exact immutable manifest, including the data selection, allowed paths, base and candidate when applicable. Resolve destination IDs against the trusted policy, including region, model and recipient where relevant. Use `local` for effects confined to the controller's boundary. Only sharing, publication, delegation and external inference can name another destination.
2. Resolve the exact `Grant(grant_id, scope, epoch, valid_from, expires_at, limits)` from the live authority. Record a unique, never reused grant ID with its issuing decision, reason and provenance. Deny if the effective policy, membership, revisions or source permissions have changed. An epoch is a positive generation of the project authority.
3. Call `require(grant, scope, epoch=epoch, now=now, revoked=revoked, limits=request)`. Supply authoritative UTC seconds and an explicit live revocation result for this grant. Only a normal return allows proceeding. Stop on any error. Return a generic denial outside the trust boundary. Keep minimal reason codes locally under audit policy.
4. Both bounds and requests use `Limits(bytes, seconds, cost_microusd, retain_until)`. Use exact nonnegative integers below 2^53 and at least one second. Bound the entire action within the half-open grant window. Set cost to zero outside inference and delegation. Only `persist` can set a nonzero deadline, an absolute UTC second covering the requested duration and no later than grant expiry. Stop reading and purge at that deadline. The controller must enforce actual byte and time limits. F05 additionally reserves aggregate resources and spend. This function neither debits balances nor authenticates callers.
5. Recheck under the live authority immediately before each effect, including resume and delivery. Serialize authorization with revocation and the effect's commit point. An earlier successful check cannot be replayed as a permit. Block uncertain effects pending reconciliation. Apply idempotency separately.

## Withdrawal and deletion

Treat revocation as effective for work in flight. Fence pending actions, stop affected workers, invalidate dependent evidence and suspend derived versions. A revoked warning may leave a separately authorized note. A withdrawn persistence grant requires removal of its data and derivatives. Filter secrets before capture or export. Exclude private conversations, reasoning, environment values and ignored files by default.

Track deletion obligations separately from restorable data, including replicas and backup expiry. Apply them before serving restored content. Withhold affected access while cleanup remains unverified. Keep only the audit metadata needed to enforce the withdrawal. Undoing a file change, reverting to an old version or restoring a backup cannot reinstate permission. F14 owns durable authority and recovery. L01 owns the evidence index and physical cleanup.
