# C08 · Product facts by fragment

[Product](../../tools/factory/product.py) reduces a single project's [v1 product events](protocol.md) and matching `product_change` records in memory. It works with no Job, queue, network or disk. Serialize calls per project. A trusted controller attributes each change and checks its source before admission. Keep the original logical change ID across retries, PR revisions, squash commits and mirrors.

## Admission

Create `Product(project_id)`. Call `apply(event, change, scope=scope, grant=grant, epoch=epoch, now=now, revoked=revoked, final=receipt)`. Omit `final` except on acceptance. Obtain the actor, review scope, grant, time, epoch and revocation status from the live authority. The review object is the logical change ID at the exact revision. Bind `permission_ref` to the review grant ID. The grant covers the two compact JSON lines and at least one second. No review permission allows persistence, synthesis, warnings, editing or publication.

Use the change ID as the stream ID. Start sequence and revision at one. Increase sequence for each new event and revision when the change is revised. Group related fragments under the same change. Use `origin_ref` for the stable source, `event_id` for its stable notification ID, and a project-unique `payload_ref` for the fact ID. A fragment fingerprint must cover the selected region's identity and exact observed content. Generate it independently of candidate claims. Supply provenance through opaque authorized references.

| Event | Evidence required | Effect |
| --- | --- | --- |
| `product.reviewed` | Per-fragment reason `approved` or `rejected` | No sample. A rejected review cannot support acceptance. |
| `product.corrected` | Explicit correction. Link `previous_ref` to the exact prior fact if replacing one. | May support a separately authorized warning preview. Withdraw the superseded fragment and its evidence. |
| `product.accepted` | `previous_ref` names a current approved review or correction for this exact revision and fragment. Supply an independent `Final` receipt. | Add one sample for the final fragment. |
| `product.reverted` | `previous_ref` names the active acceptance or correction. Identify the retired fragment, even when undo changes the resulting tree. | Withdraw only the affected evidence. A reversal never teaches the opposite rule. |

Construct `Final` inside trusted code after the local reviewer confirms exactly what was kept (`source="local"`) or after reading back the merged target branch (`source="merged"`, both commit and PR references required). Match project, actor, origin, change, revision, base, observed final tree, fingerprint, evidence and source references. Never deserialize this receipt from a worker, webhook or open PR. If the final fragment differs, retain the correction and require fresh review of the actual fragment. If attribution is uncertain, withhold acceptance and reconcile.

## Replay and withdrawal

`Effect.kind` is the verb in the table or `duplicate`. `fact_id` identifies the canonical fact. A new positive alone returns `sample=(project_id, change_id, revision, fragment)`. The active keys are available through `samples`. Count `independent_count` once per logical change. A later correction or partial undo returns the affected fact IDs in `withdrawn`, including the observation supporting an acceptance. Suspend dependent work before further use. Capture and persistence require separate live grants even for positive samples.

Exact redeliveries are inert. Reject changed payloads under reused IDs, gaps, stale associations, repeated retirement and new events attempting to reactivate retired fragments. Errors leave the prior state unchanged. Suspend consumption on reconciliation errors or reaching the 4,096-event in-memory limit. A durable controller must preserve sequence, deduplication and retirement across restoration and must honor deletion and retention before reuse. This reducer performs no automatic persistence.

## Development check

In a temporary Git repository, reject an exposed command, correct only its visibility, squash the branch, read back the target tree, replay the acceptance and revert the squash. The observed sample count went from zero before integration to one after both notifications and zero after reversal. A separate local run exercised confirmation without a Job, superseding an accepted fragment, partial undo, cross-project rejection, stale receipts and delayed duplicates. Unrelated samples remained active. These checks cover the fact contract. Remote connector authentication and durable learning storage require their own validation.
