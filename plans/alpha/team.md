# TeamAPI usage

`TeamAPI(authenticate, resolve)` is the synchronous authenticated boundary. Exact methods are `request(credential, tenant, project, line)`, `pending(credential, tenant, project, limit=64)`, `acknowledge(credential, tenant, project, receipt_id)`, `admin_revoke(credential, tenant, project)`, `admin_purge(credential, tenant, project)`, and `admin_delete(credential, tenant, project)`.

The trusted host alone authenticates. `authenticate(credential)` must return `(tenant, actor, role, allowed)`. `resolve(tenant, project)` must return a matching `TeamBackend`. No credentials are stored and no HTTP service is provided.

Roles are limited. `reader` may use `get` and `follow`. `operator` adds `create`, `pause`, `answer`, `resume`, `cancel`, and `retry`. `reviewer` adds `approve_publication` and `revoke`. `admin` has all actions. `coordinator` may only list and acknowledge pending commands. `approve_publication` is an action name only, not a claim of host approval.

# TeamBackend usage

Signature `TeamBackend(root, tenant, project, *, attest_retired=None, journal_purge=None)`. Methods include `get_job(job_id)`, `follow_job(job_id, after)`, `submit(actor, record)`, `pending(limit=64)`, `acknowledge(receipt_id)`, `revoke()`, and `purge()`.

Restart reopens the same private root, tenant hex directory, and project hex directory. `revoke()` moves state 0 to 1 and blocks normal transactions. `purge()` requires both callbacks, revokes if needed, rejects pending journal intents, rechecks state, asks the host to attest worker retirement, deletes command rows, invokes journal purge, then moves state to 2. Exceptions and false callback results are denied, conflict, or indeterminate. Retry purge after uncertainty. Never treat uncertainty as success.

Purge is logical deletion of backend commands and journal events and intents. It is teardown scope, not claimed physical filesystem removal. With 255 byte filenames, deployment IDs are limited to 127 UTF-8 bytes because directory names are hex encoded.

Bind the journal callback with `Journal(path, project)` and preserve `purge_retired(self, tenant, project, path)`.

backend = TeamBackend(
    root,
    tenant,
    project,
    attest_retired=host_attest_retired,
    journal_purge=lambda t, p, path: Journal(path, p).purge_retired(t, p, path),
)

The host alone authenticates and attests retirement. `submit` rechecks `expected_revision`. Purge rechecks state and pending intents. The callback must return `True`.

## Optional Python execution host guide

`tools/alpha/factory.py` runs a plain foreground `Service` by default. `Service.request` is admission. No worker starts automatically in the CLI. `ExecutionService` is a separate embedded class for projects using it. It requires `bind(tenant, project, journal_path)` returning runner, `resolve_job` and `resolve_answer`. `runner._sched` must be a `Scheduler` over that exact journal path and project.

Authenticate operators with private external config outside the project tree. Config must pass ownership, mode, canonical path, live cwd dev and ino, service root, delegated record and SQLite checks. Add literal JSON `"execution": true` in the private config used by `tools/alpha/factory.py` to enable answer submission only for projects using `ExecutionService`. The token is never displayed. No coordinator credential or attempt runs in this process.

Host obligations. Bind callbacks and ongoing authorization must enforce tenant, project, actor, role, exact job and trusted coordinator. Serialize with the project lock. Validate privileges and private directories and files. Preserve immutable facts. For durable restart pass `original_facts` and support restore methods so retry reconstructs exact answer state. Post-ack host recovery must confirm durable decision evidence and idempotent acknowledgement.

Known limits. Execution enablement is project-specific and requires host code and private config. Failures after acknowledgement may need host recovery.

A real terminal delegated, entered waiting, accepted an answer, closed the terminal, then produced the exact new generation candidate on macOS Python 3.9 and 3.15. Scenarios used synthetic local roles. This is not live publication or production testing.

## Operations note

`service.py` local authority schema 3 stores `spent_microusd` per tenant and project outside project restores. Updates to this authority and queue charge are atomic through SQLite ATTACH with delete journal and full synchronous.

Restoring an older project queue with mismatched spend blocks reads and charges. It cannot automatically replace data or reset costs. Keep external authority and attested totals even after purge. v2 requires explicit offline reconciliation using trusted external evidence.

R06 `recovery.py` API host obligations are per source, including quiesced host proof and retired backend attestation. Local trials cover five cases per interpreter with injected external store and retirement, isolated admin, pending work, restored old project while token stayed revoked, quota drift, and missing file restore. No cloud deployment.

## Web execution host

`tools.factory.serve.main(argv=None, *, bind_execution=None)` is opt-in embedding via `tools.factory.serve` with `-I -B` isolated flags. CLI is unchanged. Without a trusted Python `bind_execution` supplied by the host, no answer processing occurs. Do not activate via JSON or HTTP.

Both coordinator and answering actor roles require host enforcement. `ExecutionService` requires `bind(tenant, project, journal_path)` returning runner, `resolve_job`, and `resolve_answer`, with ongoing authorization over tenant, project, actor, role, job, and trusted coordinator.

Acknowledgement is idempotent. An answer requires the current question, same actor, and attempt revision. Pending or stale admission rejects without stopping. Ambiguous processing may stop for manual `admin_reject` and recovery. Default schedules no workers.

## Recovery

`ExecutionService.recover_attempt` requires coordinator authentication and role. It validates tenant, project, job, attempt, generation, current event and attempt, revision, and preflight or running state. The clock must show expiry. The trusted host supplies `confirm_retired(tenant, project, attempt)` as an idempotent, read-only callback returning true only for an immutable retired process. Recovery commits `runner.expire` and repairs the queue from the journal. It neither settles budget nor terminates a live worker.

The recovery event is idempotent and returns false when already recorded. Recovery does not authorize dispatch. Next dispatch reauthorizes the creator and requires no pending actions before starting. Retry separately complies with the original attempt cap. Host binding must enforce ongoing authorization, exact journal scope, project locking, and trusted coordinator identity.

## Cancellation after a decision request

Cancel succeeds while input is waiting or after an answer is recorded but not during active processing or with an unsettled reservation. Keep one outstanding checked control per job. Pause, resume and cancel are rejected with another unacknowledged control for that job. Waiting cancellation requires the exact receipt and no outstanding reservation.

A cached binding may exist on arrival. Eviction occurs only on an exact match after closing. A fresh rebind is required after eviction. Restart also requires a fresh binding. Do not reuse stale bindings.

Host validation rejects mismatched event type, state, revision, actor, `payload_ref` or `attempt_id`.

## Attempt limits

Attempts are capped by the job's positive attempts limit, counted from committed `attempt.leased` events. The last leased attempt may complete successfully through `candidate.ready`. If it reaches preflight decision handling at the cap, it closes failed with reason `attempt_limit` only after cleanup succeeds. Otherwise it remains uncertain.

Recovery of an expired worker attested as retired emits `job.retried` queued `lease_expired` below the cap. At the cap it emits `job.closed` failed `attempt_limit`. Recovery does not settle budget or stop a live worker.

Exhausted jobs reject new `decision.required` commits and answer attempts. This change adds no automatic cancellation of previously queued waiting decisions. Normal exact receipt and reservation checks still govern cancellation.

Uncertainty may follow successful settlement where closure could not be confirmed. Host must inspect receipts, latest job and retirement. Do not blindly replay.
