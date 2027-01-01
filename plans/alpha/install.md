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
