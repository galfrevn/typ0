# Offline staging guide for PA0, PA1 and PA2

## Setup

```python
from tools.alpha.bundle import BundleError, PROFILES, allowlist, stage, verify
```

`PROFILES` contains `PA0`, `PA1` and `PA2`. PA0 is the native base with no helper. PA1 uses an optional standard Python helper. PA2 is observe only. Use `stage` with a private external target and a regular core file. Use `verify` with the exact profile, version, platform, architecture and core basename. Current staging uses an ephemeral SHA checksum check only and grants no release trust. A future trusted manifest signature verifier is not included and must be trusted before installation. Do not treat a checksum as a signature.

`stage(repo_root, core, target_root, profile, version, platform, arch)` returns `(staged_root, canonical_manifest_bytes)`.
`verify(root, manifest_bytes, verifier, profile, known_versions, *, platform, arch, core_base)` returns `True` on success.
This is an unsigned development test only. It grants no installation or rollback certification.

## Support and permissions

Payload operations require POSIX. The target root must be outside the repository, mode 0700 and owned by the current user. The staged root and directories use mode 0700. The core file and `tools/alpha/local.py` use mode 0700. Other payload files use mode 0600. Links, hard links, special files, stale entries and extra entries fail verification.

Optional Python components require Python 3.9 or later and SQLite availability. The optional terminal bridge is disabled when `AGENT_CONTROL` is unset or empty. When enabled it must name a non-empty absolute path to a trusted local executable outside the project root. Never load it from project configuration. No component process starts at terminal startup.

## Offline rollback

Keep the previous trusted staged artifact and manifest for offline rollback. Reconcile effects first. Simulate an interrupted migration and restore the previous trusted state. Preserve revocations and deletions that live outside backups. PA1 rollback restores the prior artifact without restoring revoked grants. PA2 observe only performs no rollback.

## Backup boundaries

Back up only the staged payload and manifest needed for offline rollback. Keep exports outside backup restore scope. Do not use backups to restore revoked grants or deletions. Revocation state lives outside backups.

## Preserve exports and removal

Uninstall only with explicit opt-in purge. Preserve the export directory. For PA0 verify the manifest and uninstall while the export directory remains intact. For PA1 remove the helper only with opt-in purge and preserve exports. PA2 observe only performs no purge.

Removal steps are to stop component use, reconcile effects, confirm explicit opt-in purge, remove the staged payload and manifest, leave exports intact and keep revoked grants revoked.

## Verified staging version 0.2.9

| Profile | Check | Metric | Value | Unit |
|---|---|---|---|---|
| PA0 native | Packed core | Packed core size | 340328 | bytes |
| PA0 native | Payload | Unpacked payload bytes, manifest excluded | 340328 | bytes |
| PA0 native | Sessions | Closed sessions / sessions | 2 / 2 | count |
| PA1 notices | Payload | Unpacked payload bytes, manifest excluded | 442640 | bytes |
| PA1 notices | Operations | Operations | 16 | count |
| PA1 notices | Lifecycle | Lifecycle checks | 6 | count |
| PA1 notices | Negative | Negative checks | 3 | count |
| PA1 notices | Denial | Denials | 1 | count |
| PA1 notices | Positive notices | Positive notices | 2 | count |
| PA1 notices | Review | Review time | 0.136391 | seconds |
| PA1 notices | Maximum | Maximum time | 0.164822 | seconds |
| PA1 notices | Total | Total time | 2.202725 | seconds |
| PA1 notices | Wall | Wall time | 2.517731 | seconds |
| PA2 observation | Payload | Unpacked payload bytes, manifest excluded | 499568 | bytes |
| PA2 observation | Samples | Samples | 30 | count |
| PA2 observation | RSS | Transient active helper RSS only | 23887872 | bytes |
| PA2 observation | Wall | Wall time, instrumentation included | 2.103481 | seconds |
| All profiles | Validation | macOS arm64 unsigned disposable staging | Passed | result |
| All profiles | Cleanup | Clean temporary PTYs, export canary and removal | Passed | result |
| PA2 observation | Observe scope | Synthetic observe consent status, remember, forget and denial only | No recipe activation | scope |

## Offline staged profile candidates addendum

Scope. This addendum covers five new offline staged candidates PF0, PF1, PT0, PW0 and PS0. Staging and verification are POSIX only. Current stage tests only exercise imports, checksum and PF0 queue via a temporary PTY. This addendum makes no claim of production use, signatures, user OS wide testing or complete end to end results.

### Common staging contract

- Target root must be external to the repository, mode 0700 and owned by the current user.
- Staged root and every directory use mode 0700.
- Core file and factory host file use mode 0700. Other payload files use mode 0600.
- Core size must be greater than 0 and strictly less than 358400 bytes.
- Payload files must be regular single link files. Links, hard links, special files, stale entries, extra entries and mode drift fail verification.
- Payload allowlists are explicit per profile. Stage only allowlisted files plus one core file.
- Verification requires exact profile, version, platform, arch, core basename and a trusted external verifier callback. Checksum alone is not a signature.

### Factory execution configuration and limits

All five candidates include the factory host and use the same private config rules.

- Config must be outside the project tree. Home directory must be canonical, current-user owned and not group or world writable. Parent control directory must be mode 0700. Config file must be regular, single link, current-user owned, mode 0600, opened no-follow and at most 65536 bytes.
- Required keys are v, cwd, dev, ino, tenant, project, actor, token, service_root and delegates. Optional key execution is allowed only with literal boolean true.
- Read only a bounded exact JSON file at HOME/.agent-control/factory.json.
- Absent execution uses plain Service. With execution literal true, lazily
  import tools.factory.host.ExecutionService for answer admission, with a
  local bind callback that always raises Denied. No coordinator credential or
  attempt runs in this process.
- Delegate resolution exposes only preapproved create records from delegates
  whose selection equals the reference and whose idempotency key differs.
- Supported Monitor commands are delegate REF, queue CURSOR, follow ID CURSOR,
  answer ID REV QUESTION CHOICE KEY and cancel ID REV KEY. answer is passed to
  the service boundary and fails as unsupported unless execution is enabled.
- Limits are at most 128 delegates, token size at most 4096 UTF-8 bytes and integer maximum 2^64 minus 1.
- Project cwd must match live dev and ino. Service root must be current-user owned, have no group or world bits and be disjoint from the project tree. Backend authority and queue and inbox files must be current-user owned regular single link files with no group or world bits.
- Every operation re-reads and compares immutable config and revalidates scope and backend files. Changed config, changed scope, missing files or failed checks deny.
- Optional terminal bridge is disabled when its control environment variable is unset or empty. When enabled it must name a non-empty absolute trusted local executable outside the project root. No component process starts at terminal startup.

### Restart and fail closed

- Restart reopens the same private root and encoded tenant and project directories. Revocation state blocks normal transactions. Purge requires host attestation, journal purge callback and explicit opt-in.
- Fail closed on missing or changed config, invalid manifest, verifier failure, profile or version mismatch, mode or ownership mismatch, links, hard links, special files, stale entries, extra entries and backend file drift.
- Keep revocation and spend authority outside project restore scope. Do not use backups to restore revoked grants or deletions.
- A changed policy or scope denies. Uncertainty is not success.

### Profile candidates

| Profile | Staged scope | Migration path | Support | Removal |
|---|---|---|---|---|
| PF0 | Factory baseline allowlist plus core | Stage fresh PF0 target, verify with trusted external verifier, reconcile effects, keep prior PF0 artifact and manifest for offline rollback, then switch. | Factory service, monitor, queue, journal, policy, runner, scheduler, scenarios and team. | Stop component use, reconcile effects, confirm explicit opt-in purge, remove staged payload and manifest, preserve exports and keep revocations revoked. |
| PF1 | PF0 common allowlist plus composition, product, combined, memory and recipe files | Stage fresh PF1 target, verify, reconcile composition and memory effects, keep prior PF1 artifact and manifest, then switch. | PF0 support plus composition, product, combined and memory files. | Same removal steps. Preserve exports and keep revocations revoked. Use opt-in purge for profile state. |
| PT0 | PF0 common allowlist plus remote runner | Stage fresh PT0 target, verify, reconcile remote runner effects, keep prior PT0 artifact and manifest, then switch. | PF0 support plus remote runner. | Same removal steps. |
| PW0 | PF0 common allowlist plus web console, web service and remote runner | Stage fresh PW0 target, verify, reconcile web console and remote runner effects, keep prior PW0 artifact and manifest, then switch. | PF0 support plus web console and remote runner. | Same removal steps. |
| PS0 | PF0 common allowlist plus web console, recovery, web service and remote runner | Stage fresh PS0 target, verify, reconcile recovery and web effects, keep prior PS0 artifact and manifest, then switch. | PF0 support plus web console, recovery and remote runner. | Same removal steps. Recovery host attestation obligations remain. |

## Staging at 419d8ad

Historical staging pass on worktree 419d8ad before the web hook. Outputs were identical under CPython 3.9.6 and 3.15.2 on Darwin arm64. Each interpreter ran 100 tests total. Tests are unittest counts by module.

| Profile | Files | Payload bytes | Manifest bytes | Tests | Modules |
|---|---:|---:|---:|---:|---|
| PF0 | 24 | 639904 | 3348 | 23 | g05.py 9, servicetest.py 14 |
| PF1 | 29 | 698587 | 4039 | 9 | g06.py 9 |
| PT0 | 25 | 670283 | 3484 | 36 | g05.py 9, R05-final.py 5, R05-upgrade.py 8, servicetest.py 14 |
| PW0 | 28 | 773267 | 3891 | 14 | servicetest.py 14 |
| PS0 | 30 | 798165 | 4166 | 18 | R06-power.py 18 |

Staging used isolated roots, minimal sys.path, a separate test temp for the PT0 v2 fixture and temporary installation. Corruption and wrong version were rejected. Pre and post verification passed. PF1 uses only the pre-existing local toolchain. This snapshot has no live HTTP tests, no signatures, no release and no clean machine certification. See [results](staging.json).

## Staging the web execution host

Historical staging pass for `60feef3-web` in isolated temporary roots. Matched 123 checks on CPython 3.9.6 and 3.15.2 Darwin arm64. First 3.9 attempt had 5 fork-based failures in running SQLite test processes. Cause unconfirmed. 3.15 was clean. New workers use fresh interpreters and hold reservations until termination confirmed. Both match. Server negative-role and localhost two-role staged decision delivery checks passed via trusted embedding. Staging uses synthetic data, preinstalled Python/SQLite, and Blood for PF1. CLI has no automatic runtime.

| Profile | Files | Payload bytes | Manifest bytes | Checks |
| --- | --- | --- | --- | --- |
| PF0 | 24 | 641756 | 3352 | 23 |
| PF1 | 29 | 700439 | 4043 | 9 |
| PS0 | 30 | 800796 | 4170 | 27 |
| PT0 | 25 | 672135 | 3488 | 36 |
| PW0 | 28 | 775898 | 3895 | 28 |

See [results](staging-web.json).

## Inspect a delivered change after restart

`inspect_change` is read-only. Use a fresh guard context manager for every call. Trusted guard authorization failure raises `PermissionError` and is fatal. Stop on missing or mismatched approval. Never derive authorization from displayed data.

Guarded load runs on every page. Jump directly to relevant offsets. Repeated full scans can be costly.
Offsets are byte offsets. `limit` is 1 to 256. `index` and `offset` are nonnegative. `index > 0` or `offset > 0` requires `expected_artifact_hash`. Path length bound is 1024.


An invalid index, offset, limit, hash or path raises `ValueError`. `None` means absent.

`before` and `after` are ASCII Python literals from `repr`. Do not evaluate them. `first_changed`, `before_end`, and `after_end` define byte replacement spans with exclusive ends. For the original byte sequences, these spans are `before[first_changed:before_end]` and `after[first_changed:after_end]`. `next_offset` is `None` at the end.

```python
first = store.inspect_change(
    base, approval_id=approval_id, identity=identity,
    guard=first_guard, index=0, limit=128,
)
if first is None:
    raise RuntimeError("inspect_change returned None")
jumped = store.inspect_change(
    base, approval_id=approval_id, identity=identity,
    guard=jump_guard, index=first["index"],
    offset=first["first_changed"], limit=128,
    expected_artifact_hash=first["artifact_hash"],
)
if jumped is None:
    raise RuntimeError("inspect_change returned None")
```

## Console job permission headers

The queue access badge shows your effective permissions. Reader or reviewer means you can view jobs. Operator or admin means you can cancel, pause, and resume active jobs. If answering is enabled, the badge also shows that. Refresh reloads effective access. Older hosts do not show the badge. Revocations can occur between refreshes and override what the badge displays.

The built-in console opts in automatically on each queue request by sending `X-Console-Actor` and `X-Console-Project`. Clients may opt in by sending both request headers. Partial, duplicate, or invalid IDs return 400. A mismatch with the authenticated actor or server project returns generic 403. Successful opted-in responses include `X-Console-Access`, which carries only role and feature. Reader and reviewer are read-only for jobs only. Operators and admins can cancel, pause, and resume active jobs. Answering requires the `+answer` feature. Legacy clients and hosts without the optional callback continue previous behavior. Controls are advisory. Cancel, pause, resume, and answer are still checked individually.

## Review a delivered change in the local web console

1. Confirm you have PW0 and the pre-provisioned local service.
2. Ask the host to set the optional `inspection` object in the service configuration file with exactly `actor`, `cwd`, `dev`, `ino`, and `reviews`. The host reads tenant and project from the outer config.
3. For nested reviews, the approved snapshot, and grant setup, follow the [terminal guide](terminal.md#inspect-a-delivered-diff-in-the-terminal).
4. For web access, replace only the literal `"diff"` in the grant hash with `"web-diff"`. A separate authority grant is required.
5. Connect as a reader or operator.
6. Open Delivered changes > Approval ID > Open.
7. Use More, Jump, Next, and Clear as needed during review.
8. No approvals are available here. Permissions are rechecked on each page. Browser memory may retain copies.

## Delivery database compatibility

v1 stores replacement blobs in `patches`. New v2 stores delivery content in `files` and omits `patches.replacement`. Logical artifact hashes remain exact for both versions, with patch integrity reconstructed and verified from delivery content. The database path must be private and absolute, with private parent and file modes, ownership and link checks. Schema checks use SQLite `PRAGMA table_xinfo(patches)` and require exactly the expected columns. The database project must match the configured project and ledger, with separate ledger storage.

There is no automatic conversion. New databases use v2. Rollback must not restore a revoked approval or replay a delivery. v1 remains readable and writable by the new binary. Old binaries refuse v2 databases.

## Offline staging at 451292b

Unsigned Darwin arm64 temporary install, label 451292b, both Python 3.9 and 3.15. Includes 340528 byte core. Measured file sums exclude filesystem overhead, interpreter, runtime data, installed dependencies, and manifest. Manifest verifier byte equality fixture only, no authorization or publication.

| Profile | Files | Payload bytes | Manifest bytes |
|---|---|---|---|
| PA0 | 1 | 340528 | 204 |
| PA1 | 11 | 456377 | 1569 |
| PA2 | 13 | 504127 | 1848 |
| PF0 | 25 | 681586 | 3486 |
| PF1 | 30 | 740351 | 4177 |
| PT0 | 29 | 749240 | 4035 |
| PW0 | 29 | 820389 | 4029 |
| PS0 | 31 | 846217 | 4304 |

## Offline profiles with explicit control dispatch

The measured unsigned temporary Darwin arm64 packages used the 339864 byte core at 12aaa0c plus the updated command registry. Python 3.9 and 3.15 produced identical byte counts. Fixture label 451292b is unchanged for comparison to the previous table. Payload sums exclude manifests, filesystem overhead, interpreter, dependencies and runtime data. PA0 and PA1 save 664 bytes, while the remaining profiles save 966 bytes, including 302 from the parser. No distribution or activation.

| Profile | Files | Payload bytes | Manifest bytes |
|---|---:|---:|---:|
| PA0 | 1 | 339864 | 204 |
| PA1 | 11 | 455713 | 1569 |
| PA2 | 13 | 503161 | 1848 |
| PF0 | 25 | 680620 | 3486 |
| PF1 | 30 | 739385 | 4177 |
| PT0 | 29 | 748274 | 4035 |
| PW0 | 29 | 819423 | 4029 |
| PS0 | 31 | 845251 | 4304 |

## PA2 memory measurement correction

On 2027-01-01 UTC the core at fe35151 was 339864 bytes. This corrects previous measurements including report 06:34 UTC. Any PA2 measurement from a child-only installed monitor labeled active tree was actually maximum sampled individual child RSS excluding terminal. Two new runs collected 24 and 25 simultaneous samples with at least one child. Summing RSS for the PA2 observe-only terminal and all descendants in each ps sample gave peaks of 26099712 and 26411008 bytes respectively. Their individual child maxima were 23494656 and 23805952 bytes. Both used the same 6 installed operations with restart and denial. RSS sums can double-count shared pages and sampling can miss peaks. These are not idle or isolated memory. Prior totals cannot be reconstructed.

## PA2 command boundary

The exact staged PA2 terminal omits the development module `tools/learning/_activation.py`, so `promote`, `copy`, and `rollback` remain unavailable even with valid grants. Never copy privileged code into the installed tree. Preserve revoked state across package downgrades.
