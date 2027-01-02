# Local Shared Quarantine API

## Exchange API
- Changing the model or revision requires a fresh exchange even when the digest matches, so use `read_exchanged` for original records and `read_quarantined` for local imports.
- `exchange_quarantined` is keyword only. Signature `exchange_quarantined(*, tenant_id, project_id, model_id, expected_digest, expected_revision, host, fetch, approve, validator, compatibility_local)`.
- `fetch(tenant_id, project_id, model_id, expected_digest, expected_revision)` must return a bounded `str`. The JSON object must have exactly the keys `tenant`, `project`, `model`, `digest`, `revision`, `payload`. Duplicate keys are rejected. `tenant`, `project`, `model`, and `digest` must match the expected scope. `revision` must be a non-bool integer equal to `expected_revision`. `payload` must be a dict. Maximum length is `library.MAX_BYTES + 4096`.
- `approve(tenant_id, project_id, model_id, expected_digest, expected_revision)` must return literal `True` on every call. It is called before fetch, during import review, and after sync. `validator` must be callable. `compatibility_local` is passed through.
- `host.authorize(tenant_id, project_id, digest, "sync")` must return literal `True`. `host.local_revoked` and `host.server_revoked` must return literal bool values. `host.high_water` must return a non-bool nonnegative int. Before exchange, high water must be at most `expected_revision`. After sync, it must equal `expected_revision`.
- `host.sync_quarantined(record, *, tenant_id, project_id, model_id)` must return exactly `"advanced"` or `"unchanged"` for exchange. Any other value is rejected.
- `read_exchanged(record, *, tenant_id, project_id, model_id, expected_revision, host, approve)` uses `record.digest`. `approve` is called with `(tenant_id, project_id, model_id, record.digest, expected_revision)` and must return literal `True` before and after the read. High water and live state must equal `record.digest`, `expected_revision`, and `"quarantined"`.

## Host Callbacks
- `authorize(tenant_id, project_id, digest, action)` must return literal `True` for `"sync"` where exchange or read requires it. The console revoke callback separately returns `True` only for `"revoke"`.
- `live_source(tenant_id, project_id, digest)` must return a value accepted by `sync_mod._parse_source(value, tenant_id, project_id, digest)`. Exchange and read require the parsed revision to equal the expected revision and the state to be `"quarantined"`. Revocation recheck requires the parsed revision to equal the expected revision and the state to be `"revoked"`.
- `local_revoked(tenant_id, project_id, digest)` and `server_revoked(tenant_id, project_id, digest)` must return literal bool values.
- `high_water(tenant_id, project_id, digest)` must return a non-bool nonnegative int. Missing rows return `0`.
- `sync_quarantined(record, *, tenant_id, project_id, model_id)` uses keyword arguments for `tenant_id`, `project_id`, and `model_id`.
- `_store.transaction()` must be a context manager that serializes and holds the transaction for the full exchange or read. The supplied `LocalSyncStore` transaction is reentrant.

## Console Revocation
- Set `library_store` to an absolute canonical existing user-owned single-link regular `0600` SQLite file under a `0700` parent. Keep it outside the project and outside project backups. The config is also an absolute user-owned single-link regular `0600` JSON file under a `0700` parent outside the project, with maximum size `16384`.
- Console callback signature is `library(credential, request_tenant, request_project, actor, digest, expected_revision)`. It requires matching tenant and project, `auth_actor == actor`, admin role, and live `service.queue(credential, tenant, project, 0, 1)`.
- Its `authorize(tenant_id, project_id, digest, action)` returns `True` only when scope matches, `action == "revoke"`, reauthentication still gives the same admin actor, and `service.queue` succeeds.
- `web_admin_revoke` requires the current revision to equal `expected_revision`. It sets both `local_revoked` and `server_revoked` to `1`. It returns `True` only when a row changes. Missing rows, revision mismatch, or already revoked rows produce a conflict.

Run when enabled with `python3 -I -B tools/factory/serve.py --config path`. Use command `revoke-shared DIGEST REVISION`. Bind only loopback. No network beyond loopback.

## Rollback Assumption and Limits
- The durable live source and local store must be monotonic. Revision must not roll back, and a revoked digest must not return to quarantined. High water and revocation must remain monotonic forever. If the live source can roll back, the checks are unsafe.
- Fetch is host supplied. Quarantine is inert. No automatic execution. No distributed service certification. No production readiness claim. No new dependencies or public contract changes.
