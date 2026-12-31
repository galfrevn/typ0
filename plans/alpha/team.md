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
