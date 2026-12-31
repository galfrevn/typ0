# Common SDK client contract

This is the public client contract for the supplied v1 component protocol and the supervised process adapter. It describes required client behavior. It does not claim that every deployed server or external client implements it, and no certification is implied. The supplied reference readers validate v1 events and cursors. The adapter covers one native ask stream.

## Capability and version

Negotiate supported protocol versions, record kinds, actions and execution profiles before invocation. Fail closed when capabilities, schema, `v` or record kind are absent or unsupported. Require `v` equal to 1. Reject unknown control fields, duplicate keys, invalid event and state pairs, bad limits and malformed frames. Never downgrade or infer support from a successful process exit.

## Operation mapping

Admission and invocation use `create` with `expected_revision` zero and an idempotency key. Followers use read-only `get` or `follow`. Pause, answer, resume, retry, cancel, approve_publication and revoke target an exact `object_id` and `expected_revision`, plus an idempotency key. The server compares revision and replays an identical committed request by project, actor and key. Reject key reuse with changed content.

Operation events use stream kind `operation` with operation.selected, operation.abstained, candidate.ready, evidence.stale and verification.finished. Product and learning events can run without a Job. When linked to a Job, include `job_id` and `job_revision` together, and include `attempt_id` only with `job_id`. A job stream uses the Job ID and advances revision on job.accepted. After job.closed, require a new revision.

## Roles and authority

Authenticate actor and installation independently of every record. Authorize references against current project, principal, purpose, revision, destination and policy. A parsed record grants no permission, and clients cannot write authoritative state. Keep launcher, model and coordinator roles isolated. Use an ephemeral workspace, explicit environment, bounded I/O and no inherited credentials or direct provider access. Enforce access and resource limits before launch. Model-free abstention or waiting_input must not start inference or imply approval.

## Process outcomes

Require one matching start and terminal result, clean EOF and consistent exit. Ignore unknown additive progress kinds and use typed fields only. Only `typed` exposes a checked value. Independent verification still decides product success. `completed` alone does not. An ambiguous or schema-valid invented result ends the read-only attempt and goes through the decision protocol.

For `denied` or `detached`, withhold the value even on exit zero. Malformed, truncated, incompatible, missing or inconsistent streams produce no product conclusion. Compare decimal reported, estimated or partial dollars with integer usage.cost before exposing cost_microusd. Missing prices remain `unknown` with no amount. Partial cost covers only known charges. Retain reservations until reconciliation. Cancellation propagates through teardown, retires the entire attempt and quarantines when destruction is unverified. Each retry or repair needs prior authorization.

## Cursor and recovery

Bind one cursor to project, stream kind and stream ID. Restore it atomically with the projected state and last confirmed event from a trusted snapshot. Accept sequence one onward. An exact repeat of the last event is idempotent. Same sequence with changed content is conflict. Older events are stale. Gaps require replay or a fresh snapshot. Rejection leaves the cursor unchanged. Discard a partial final line. Reconcile uncertain delivery before retry. Errors may return current_revision or cursor. No error authorizes broader access.
