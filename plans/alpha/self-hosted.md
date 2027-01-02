# PT0 administrator guide

PT0 is an integration library for a limited embedded Python host. The host supplies authentication, persistence, isolation, transport, authorization, result verification, and retirement callbacks. No server or transport starts automatically. No cloud deployment or external certification is provided.

## Host requirements and validation target

Use a supported deployment host. Provide private POSIX directories owned by the effective user with mode 0700. Keep host configuration outside the project tree. Required callbacks, standard library modules, `tools/alpha/bundle.py`, and private configuration must exist before startup. Refuse missing callbacks, missing dependencies, or unsupported host conditions. Do not substitute files.

Local validation target is macOS 26.3.1 Darwin arm64 with CPython 3.9.6 or 3.15.2 and SQLite, platform string `darwin` and exact architecture `arm64`.

## Roles, storage, and data boundaries

The trusted host alone authenticates through `TeamAPI(authenticate, resolve)`. Keep credential issuance, operator, reviewer, and admin duties separate.

TeamAPI role permissions govern only TeamAPI methods. `reader` may use `get` and `follow`. `operator` adds `create`, `pause`, `answer`, `resume`, `cancel`, and `retry`. `reviewer` may use `get`, `follow`, `approve_publication`, and `revoke`, but may not operate. `admin` has all TeamAPI actions and is separate from `coordinator`, which may only list and acknowledge pending commands. `approve_publication` is an action name only and does not claim host approval. TeamAPI roles do not grant Service actions. Service admission requires host authentication, host callbacks, and supported deployment configuration. Service restricts supported control actions to `create`, `pause`, `resume`, `cancel`, `get`, and `follow`.

The service stores hashes of role tokens in authority SQLite. Re-evaluate role callbacks after a role change and on every reauthorization. The host owns `store.lock` and `latest`. `save` is monotonic against external state.

Keep authority SQLite, host metadata, configuration, and anti-rollback state outside project restores. Purge is logical deletion. Physical files, backups, authority accounting, tombstones, checkpoints, and audit data remain retained.

## Isolated startup

Stage below a private external root. Mount the verified payload read only. Start the host with isolated interpreter flags. No worker starts automatically. Host callbacks bind tenant, project, actor, role, exact job, attempt, and trusted coordinator. Serialize with the project lock. Reauthorize after restart and after eviction. A fresh binding is mandatory after restart.

## PT0 profile staging and verification

The pinned PT0 profile is optional. The separate approval authority must supply an authenticated detached manifest or authenticated digest. An adjacent hash is insufficient. Read `approved_version` before staging. `bundle.py` runs outside the shipped payload on the trusted staging host. The bundle rejects links. `host_core_path` is an absolute trusted `Path`. The function returns `staged, manifest` after verification and writes no candidate file.

from pathlib import Path
import hashlib
from tools.alpha import bundle

PROFILE = 'PT0'

def stage_and_verify(repo, host_core_path, payload_root,
                     read_approved_version, read_authenticated_digest,
                     platform, arch):
    approved_version = read_approved_version(PROFILE)
    authenticated_digest = read_authenticated_digest(PROFILE)
    core = Path(host_core_path)
    if not core.is_absolute():
        raise ValueError('host_core_path must be absolute')
    core_base = core.name
    staged, manifest = bundle.stage(
        repo, core, payload_root, PROFILE, approved_version, platform, arch
    )
    def verify_manifest(data):
        return hashlib.sha256(data).hexdigest() == authenticated_digest
    bundle.verify(
        staged, manifest, verify_manifest, PROFILE, approved_version,
        platform=platform, arch=arch, core_base=core_base,
    )
    return staged, manifest

## Service embedding

Instantiate `Service` with host supplied authentication and storage. The caller owns storage and authentication integration. No server starts automatically.

from tools.factory.service import Service
service = Service(
    host_root,
    projects=host_projects,
    roles=host_roles,
    quota_microusd=host_quota_microusd,
    snapshot_api=host_snapshot_api,
    evidence_verifier=host_evidence_verifier,
    attest_retired=host_attest_retired,
)

`ExecutionService` is separate for projects using it. It requires `bind(tenant, project, journal_path)` returning runner, `resolve_job`, and `resolve_answer`. Host binding and ongoing authorization enforce tenant, project, actor, role, exact job, and trusted coordinator. Serialize with the project lock. Host role callbacks must reflect changed roles. Without a trusted host supplied `bind`, no answer processing occurs.

For `ExecutionService`, `recover_attempt` requires coordinator authentication, a host `confirm_retired` callback returning true only for an immutable retired process, expiry, and valid project journal scope. It does not dispatch or settle budget. Cancel succeeds while input is waiting or after an answer is recorded. It does not succeed during active processing or with an unsettled reservation. Keep one outstanding checked control per job.

## Migration and backup

For migration, take the host offline and hold exclusive use. Call `migrate_v2` with `confirm_offline` and `verified_spent`. Both are callbacks. `confirm_offline` takes no arguments and must return literal `True`. `verified_spent(tenant, project)` returns trusted external spend as an integer equal to the queue sum and not exceeding quota. Preserve history. Block mismatch and escalate. Keep external authority and attested totals after purge. Version 2 requires offline reconciliation from trusted external evidence.

### Interrupted authority upgrade

A journal from an earlier attempt blocked retry. The private copy and staging rollback journal need extra disk space. Run only on an exclusive host with no simultaneous writers. Power loss durability is unverified. An abrupt crash may leave private `.migrate-*` staging directories containing sensitive copies. Inspect them explicitly and retire them safely only on an exclusive host. Never restore them. If replace completes without a delivered acknowledgement, check the trusted version and evidence before resuming. Version 3 must not migrate twice. Version 2 may retry only under normal conditions. Existing authority and sidecar checks and spend checks remain in force.

For backup, take the host offline. Fail if `-wal`, `-shm`, or `-journal` sidecars exist. Do not ignore them. Capture `queue.sqlite`, `inbox.sqlite`, and `journal.sqlite`. Preserve live external anti-rollback state, authority, retired markers, and exports.

## Recovery, offboarding, and removal

Use the trusted external checkpoint store only through the `lock(scope)` context manager, `save(scope,record)` returning an increasing positive integer, and `latest(scope)` returning `(sequence, authenticated record)` under lock. Read back immediately and exactly, preserving field types. The store enforces durable monotone tombstones and never replaces them with backups.

If save acknowledgement is missing, reconcile offline. Retry an existing tombstone only with a preexisting local retirement marker and the exact earlier checkpoint sequence. Missing or mismatched evidence blocks purge. Bounded verification cannot replace host quiescence or prove physical backup deletion.

Construct `Recovery(service, checkpoint_store, audit, region, host_quiesced)`. `recovery.checkpoint(credential, tenant, project)` requires admin authentication, `host_quiesced` true, no pending commands or intents, and queue cost equal to live spend. It saves aggregate metadata.

`recovery.verify_restore(credential, tenant, project)` requires admin authentication, quiesced host proof, retired backend attestation, and a latest record matching files, queue, active inbox, journal, and spend.

`Offboard(...).offboard(credential, tenant, project)` verifies the checkpoint, retires the project, writes an external tombstone, purges, and verifies zero commands, jobs, events, and intents. State 2 occurs only after purge. The service retired marker outside the project is independent of inbox state and is not state 2.

Remove only the verified payload after offboard verification and runner disconnect proof. Rollback is limited to payloads. Do not reverse revocations, reset epochs, or overwrite live authority. If denial follows a commit, reconcile with trusted external state before retry.

## Runner retirement and incident support

Before purge, recovery, or runner restart, disconnect the host transport. Prove through host inventory that every old runner is retired. Supply immutable whole-term retirement evidence. Never infer retirement from exit, process death, timeout, or callback failure.

Call `authority.recover(root, verify_retired)` only with whole-term retirement evidence, quiescent proof, anti-rollback approval, and a verified journal. Quarantine partial or corrupt roots. Do not repair or reset them. The authority wrapper is single host with one writer and permits no forks, threads, or reentrancy.

On ambiguity, spend drift, missing file, failed callback, timeout, or conflicting evidence, keep the host offline, preserve evidence, and escalate to the host security owner and authority owner.

## Host costs

Host costs include authentication integration, private storage, isolation, transport, authorization, result verification, retirement callbacks, backups, retained evidence, incident response, and ongoing support. No measured performance claim is made.

## Recovering an uncertain submission

The offline loopback console retains the control command and original idempotency key only in the live page session. This applies when the request is interrupted, returns a malformed 2xx, or returns a 5xx. On reconnect, wait for replay of the selected job event. Select **Retry same submission**. Do not issue a new command until the uncertainty is resolved. Follow events for the actual outcome. After reloading or signing out, the safety record is gone. Reconcile with the trusted host first. Learning changes and shared digest revocations use a separate surface. They have no automatic retry. An unknown notification should be cleared only to check status or consult the host before any new mutation.
