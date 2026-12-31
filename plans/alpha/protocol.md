# Component protocol v1

C02 defines records at the boundary of the optional components. The existing [native stream](../../tools/sdk/README.md) retains its own format. An adapter must interpret the process exit and final result before proposing an event. A successful process alone cannot establish a product verdict.

## Framing and trust

Use one UTF-8 JSON object per line with exactly one final LF, no CR or BOM, and unique decoded keys. The endpoint selects the record kind. All records carry integer `v` equal to 1 and `project_id`. Bound the reader before buffering a whole line. Allow 4,096 bytes per event or 65,536 per other record including LF, eight levels of containers and 512 commas and colons outside strings. On overflow reject the frame and close the stream. On a partial final line discard it and resume from the last confirmed cursor.

Identifiers and reason codes match `[A-Za-z0-9][A-Za-z0-9._:-]{0,127}`. Treat them as opaque. No ID is a filesystem path. Use unsigned decimal integers up to 9,007,199,254,740,991, whole Unix seconds in UTC, and microdollars for financial limits. Revisions, epochs and generations start at one. ID and path lists have at most 128 distinct items. Objectives contain up to 8,192 printable characters including tab and newline. Reject unknown control fields. Optional descriptive metadata lives behind `description_ref`, which readers can ignore.

Authenticate the actor and installation independently of each record. Authorize every reference on resolution against the current project, principal, purpose, revision, destination and policy. Bind references to immutable versions. Never put credentials, chat text, tool output, local paths or hidden scenarios in an event. A parsed record grants no permission. All state changes belong to the component holding current authority.

## Records

[Python](../../tools/factory/protocol.py) defines the closed field sets and validates all record kinds. `decode(line, kind)` accepts bytes from a bounded reader. `validate(record, kind)` checks materialized records from a trusted decoder. Both default to `event`. The [TypeScript SDK](../../tools/sdk/events.ts) independently consumes the event projection from a `Uint8Array`.

| Kind | Binding |
| --- | --- |
| `project` | Trusted installation, organization, canonical repository, regions, policy, permissions, budget and retention. |
| `job` | Request revision, origin, objective, base, selection, input snapshot, scoped paths, publication ceiling, acceptance, profile, dependencies and limits. Resolve paths against an isolated tree. Check dependency cycles at admission. Mediated profiles require a model reference. |
| `attempt` | Job revision, phase, authority epoch, lease generation, owner, expiry, executor, workspace, assumptions and reservation. Preserve consumption and exit cause on closure. |
| `candidate` | Exact source, selection, snapshot, resulting tree, bounded diff and artifacts, assumptions and dependency manifest. |
| `verdict` | Candidate, revision, scenario, environment, usage and evidence. Product, preservation and infrastructure each require an independent `pass`, `fail` or `indeterminate`. |
| `decision` | Stable decision ID, actor, object revision, policy, purpose, destination, reason and half-open interval from issue to expiry. Publication also binds base and candidate trees. |
| `delivery` | Stable delivery ID, candidate, exact tree, diff, destination and reconciliation status. Reconcile `uncertain` before retrying. |
| `product_change` | Observed source and final trees, change revision, fragment, actor, evidence and use permission. A previous fact, candidate, Job, commit or PR is optional. |
| `operation` | Versioned source contract, dependencies, examples, metrics, provenance, authorization, lifecycle state and optional predecessor. Resolve the source separately in the restricted runtime. |

## Replay

Bind one `Cursor(project_id, stream_kind, stream_id, last)` to each stream. Omit `last` for a new stream. A trusted snapshot pairs the projected state with the entire last confirmed event. Persist both atomically. Both consumers accept the following two complete frames in order for a local correction and acceptance without a Job.

```jsonl
{"v":1,"project_id":"cli","stream_kind":"product","stream_id":"change7","seq":1,"event_id":"e1","actor":"alice","type":"product.corrected","at":1800000000,"state":"corrected","reason":"visibility","payload_ref":"fact1"}
{"v":1,"project_id":"cli","stream_kind":"product","stream_id":"change7","seq":2,"event_id":"e2","actor":"alice","type":"product.accepted","at":1800000001,"state":"accepted","reason":"confirmed","payload_ref":"fact2"}
```

Order by stream sequence from one. Keep a durable uniqueness constraint on event ID per stream at the producer. `accept(line)` returns the next validated event and advances the in-memory cursor. An exact repeat of the last event returns Python `None` or TypeScript `null`. The same sequence with changed content is a conflict. Reject older events. A gap requires replay or a fresh snapshot. Rejection leaves the cursor unchanged.

A `job` stream uses its Job ID as stream ID and carries `job_revision`. Each `job.accepted` advances the revision by one. After `job.closed`, only a new revision can start. An attempt event requires `attempt_id`. Other streams (`product`, `learning`, `operation`) can outlive a Job or run independently. Include both Job fields when linking to a Job. The event tables in both readers define allowed event and state pairs. The coordinator validates the actual transition, authority, lease and evidence before emission.

## Control and errors

The trusted ingress creates a `control` record with the verified actor and object ID. `get` and `follow` are read-only. Follow from the confirmed sequence or zero. Mutations require an idempotency key and expected revision, zero only for `create`. The caller can supply an objective, origin and selected changes. The server resolves these references and sets the policy, permissions and spending ceiling. `pause`, `resume`, `cancel` and `retry` target the exact revision. `answer` names a question and choice, `revoke` names a decision and `approve_publication` names both trees and destination.

Within one transaction, compare the revision and replay any already committed identical request by project, actor and key. Reject changed content under the same key. An authorized caller can receive an `error` record with `current_revision` or `cursor` for recovery. Never return another project's state. Local rejection raises `ProtocolError` with a stable `code`. Malformed input, resource limits, incompatible versions and unsupported actions use `invalid`, `limit`, `version` and `unsupported`. Stream and revision failures use `scope`, `stale`, `gap` and `conflict`. Enforcement and infrastructure can also report `denied`, `expired` or `indeterminate`. No error authorizes a retry with broader access.
