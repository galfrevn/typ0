# Alpha runners plan

Use the existing in-memory RunnerRegistry protocol without shell execution. The host supplies trusted registered identities through principal, project and runner_id, a durable monotonic epoch across restarts and revocation, and one serialized registry per authority term. Preserve exact pinned version, capabilities and effective limits within runner and lease bounds.

Registry behavior covers stale identity, epoch, generation, deadline and state checks. It deduplicates receipt and finalization, expires deadlines, prevents concurrent active work and blocks reassignment until verified teardown. Snapshots are validated scoped manifest metadata, including paths, sizes, hashes and configured byte limits. Receipt and teardown callbacks are trusted local functions. Remote results stay untrusted. The registry stores only a result digest. The host independently verifies results and maps callbacks to actual runner and teardown proof.

The optional PT0 authority API is a SQLite-backed single-host POSIX wrapper around RunnerRegistry. It is measured only on Darwin arm64. It provides explicit initialization and recovery, a real single writer through an exclusive nonblocking lock, and a private root owned by the effective user with root mode 0700 and database mode 0600. Each context uses one new durable epoch. The wrapper is single-host and permits no forks, threads or reentrancy. Only epochs and pending state persist. Existing exact-type adapters cannot use this wrapper.

Recover requires host-supplied exact whole-term retirement evidence before pending state can clear. Both restart after a crash and clean exit require that evidence. The wrapper never infers retirement from exit, process death, timeout or callback failure, and refuses uncertainty. The host must durably inventory live terms and independently verify retirement, results and teardown. There is no automatic resurrection. External anti-rollback is required because filesystem rollback and host compromise are outside protection. Rollback and offboarding require the same verified retirement before later terms.

The host owns durable persistence, multi-process and authority serialization, callback implementations, result verification, network transport, byte content transfer, isolation, runner execution and durable inventory.

Provisioning must be serialized offline. Do not use a root until initialization is acknowledged. If interrupted before any work is served, quarantine the partial root. Independently verify through host inventory that it was never activated. Provision a fresh root at a new absolute path only for a provably new authority. If activation or authority status is uncertain, block. Do not repair empty or corrupt state, resume an unknown root, or reset an epoch. Restore correct durable state under an external monotonic floor and reconcile before proceeding.

## Local Docker digest recovery

Optional dedicated local Docker digest lifecycle. Not in staged PT0.

Use the same single root for both initialize calls. Call `authority.initialize(root)` first, then `retirement.initialize(root)`. Offline initialization is allowed only for a brand new authority. Do not use offline initialization for an existing authority or as a reset.

Use the pinned installed image with local Docker 28.3.3 only. Use `Authority` as the registry with `store = retirement.Retirement(root, image_id)`. When calling `verify_snapshot`, pass `journal=store.record`. Permit one job per epoch. Keep the journal durable and satisfy the verifier checks before any recovery action.

Recover with `authority.recover(root, lambda epoch: store.retire(epoch, verify_quiescent))`. This is valid only after the verifier has proved old processes stopped, identity, and no outstanding requests. Mandatory external antirollback must confirm the epoch decision. Refuse recovery of running containers. Block intent-only records and require manual reconciliation instead of automatic removal. Do not remove an intent-only record.

Distinguish ordinary cancellation cleanup, which may remove a known active job, from post-crash recovery. Do not use cancellation cleanup as crash recovery. Recovery must not act without the verifier proof and antirollback approval.

No automatic credential access. The Docker path uses the fixed environment and host socket only.

If the issuer stops between creation and recording the container ID, call only `store.reconcile_created(epoch, cid, authorize, verify_quiescent)`. Require an independent trusted inventory matching `authorize(epoch, lease_id, image_id, name, owner, cid)` and `verify_quiescent(epoch)` each literal `True`, plus actor, project and antirollback approval. A missing container remains blocked. This step saves identity only and leaves the term pending until separate recovery.

## Reduced local digest limits

Local digest uses a 1 task cgroup PID ceiling vs 64 and 8 MiB combined memory/swap vs 64. No added operations. Fixed pinned local engine 28.3.3 with cached Alpine 3.22. Offline v3.15 synthetic sizes 0, 6, 1 MiB, 4 MiB, 8 MiB, 64 MiB passed teardown and digest under old and new profiles. One maximum sample measured 908.849 to 919.722 ms and child CPU 340.549 to 337.651 ms with no speedup. Costs exclude daemon and VM. The cap is not actual usage or RSS. Cancellation and exit after create passed with the new cap. Exact cleanup remains by ID, name and owner. Created and exited historical profiles are accepted only for retirement. No inference or general remote certification.

## Local Docker measurement

The measurement used runtime version 3.15.2 on arm64 Darwin with pinned 28.3.3, a cached image, and three local 64 MiB digest trials. Verification confirmed the host SHA and the recorded absence of a container ID and name. Wall time is host wall time. The CPU column reports the largest observed active container total_usage counter in ms. Max memory is sampled container usage in bytes.

| Trial | Wall ms | Python ms | CLI ms | Max CPU total_usage ms | Max memory bytes | Samples |
|---|---|---|---|---|---|---|
| 1 | 957.924 | 388.951 | 341.782 | 294.791 | 1437696 | 17 |
| 2 | 995.804 | 382.725 | 341.108 | 301.542 | 1368064 | 18 |
| 3 | 984.010 | 397.352 | 340.711 | 303.109 | 1200128 | 18 |

Trial 1 had one failed sample. Sampling made 18 attempts and produced 17 samples. Process sampling grouped processes by executable basename. PID sets were stable before and after each sample at 10 ms resolution. See the [measurements](docker-cost.json).

For the digest job, process CPU ranges are backend 0.78-1.20 s, virtualization 20-30 ms, and VM 1.75-1.91 s. For the 1 s idle control, process CPU ranges are backend 10-20 ms, virtualization 0 ms, and VM 0-10 ms. Process RSS ranges are backend 939776-939952 KiB, virtualization 75696 KiB, and VM 1686352-1701680 KiB. The shared VM, backend, and virtualization wrapper process figures overlap. Summing them would double-count work.

## SSH SHA-256 digest subsystem

Limit use to one controlled single-file SHA-256 subsystem in `tools/remote/ssh.py` for `snapshot-digest-v1`. Validate one manifest entry, send bytes over SSH, and accept only the matching SHA-256 digest.

Offline synthetic tests use OpenSSH in a disposable local container. One sleep child still ran inside after local termination. Confirmed container absence took 262 ms and 285 ms from cancellation.

Use `verify_snapshot(..., defer_finalize=True)` because default immediate finalization would be unsafe here. Call `registry.verify_dedicated_claim` first. Invoke `registry.finalize_dedicated` only after verifying digest, cost receipt, authorization, and teardown proof bound to the exact instance. On revocation withhold the result, terminate, and verify descendants. Quarantine unknown state.
