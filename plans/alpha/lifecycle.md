# Profile installation and recovery

Verify the signed component manifest before installation, checking exact versions, declared capabilities, runtime and machine compatibility, and hashes and sizes. Install only local packages in a clean offline procedure, with no downloads. For optional Python components only, check Python 3.9+ and SQLite availability.

Use requires explicit opt-in and a restart. Simulate an interrupted migration, restore the previous trusted state, and preserve revocations and deletions that live outside backups. Reconcile effects first.

Uninstall with opt-in purge, preserving exports. Measure actual total unpacked and packed bytes, first frame and process tree memory, and report other costs. Make no assumptions about networking outside the local exercise.

## Profiles

| Profile | Dependencies | Acceptance exercise |
|---|---|---|
| PA0 native base | No helper | Offline clean install on pinned native target, restart, verify manifest, then uninstall while export directory remains intact. |
| PA1 alerts | Standard Python helper optional | No queue. Run the correct triggering case and the silent case, then revoke. Restart preserves state. Roll back to prior artifact without restoring revoked grants. |
| PA2 isolated operations | POSIX applicable | Isolated local operation, interrupt migration mid-flight, verify integrity, resume, then purge with exports retained. |
| PF0 offline queue | Python 3.9 and SQLite helper | Queue without memory. Exercise cancellation, answer, and recovery. Restart retains queue. Uninstall leaves exports and queue exports untouched. |
| PF1 combined | Python 3.9, SQLite, POSIX where applicable | Combined local operation, interrupted migration recovery, rollback to old artifact with revoked grants remaining revoked, metrics captured. |
| PT0 self-hosted | Authorized test environment required | Terminal-closed operation and runner loss in authorized environment only, pinned manifest verified, restart, reversal without grant resurrection. |
| PW0 web | Authorized test environment required | Two accounts with a stale decision in authorized test environment, restart, purge without deleting exports. |
| PS0 managed | Authorized test environment required | Backup restores, region handling, and offboarding in authorized test environment, pinned manifest, uninstall preserving revoked-grant state and exports. |

Network is disabled only for local installation exercises.
