# Quality plan

This plan references lifecycle.md for lifecycle detail and baseline.md for supplied reference data. quality.py is the evaluator. This plan grants no authority to release or activate any artifact.

## Targets and records

A valid target has nonempty text for profile, platform, architecture, version, core, policy, verifier and permissions. Components must be a tuple of unique id and version pairs. Components may be empty only for PA0. ceiling_us is an integer and must be positive for PA0, PA1, PA2, PF0 and PF1, otherwise zero.

Every required check needs exactly one matching record. A record must equal its target and have nonempty actor, reviewer and evidence text. Actor and reviewer must differ. issued and expires must be nonnegative integers with issued <= now < expires. status must be pass. A nonnull measurement must be a positive integer. first_frame_p95 also requires local profile status and measurement <= ceiling_us. core_bytes requires measurement < 358400. idle_peak_bytes requires measurement < 8000000. Other checks accept null or positive measurement. Missing, invalid or duplicate records fail. An invalid target returns its required checks, or target if the profile is unknown. Invalid now returns all required checks.

## Required checks

All profiles require clean_install, restart, migration, removal, rollback, missing_dependency, rights, resilience and bounded_resources. PA0, PA1, PA2, PF0 and PF1 also require core_bytes, first_frame_p95 and idle_peak_bytes.

| Profile | ceiling_us rule | Additional checks |
|---|---|---|
| PA0 | Positive | manifest_verify, uninstall_preserve_exports, offline_recovery |
| PA1 | Positive | trigger_case, silent_case, revoke, restart_state, rollback_no_grant_restore, offline_recovery |
| PA2 | Positive | isolated_operation, migration_interrupt, integrity_verify, migration_resume, purge_preserve_exports, offline_recovery |
| PF0 | Positive | python_sqlite, queue_without_memory, cancellation, answer, recovery, restart_queue, uninstall_exports, queue_exports, offline_recovery, online_recovery |
| PF1 | Positive | python_sqlite, combined_operation, interrupted_migration, rollback_revoked_grants, metrics_captured, offline_recovery, online_recovery |
| PT0 | Zero | terminal_closed, runner_loss, authorized_env, manifest_verified, restart_authorized, reversal_no_grant_resurrection, online_recovery |
| PW0 | Zero | two_accounts_stale_decision, authorized_env, restart_authorized, purge_exports, online_recovery |
| PS0 | Zero | backup_restore, region_handling, offboarding, authorized_env, manifest_verified, uninstall_revoked_exports, online_recovery |

## Platform and profile matrix

quality.py defines no fixed platform list. It requires nonempty platform and architecture text and exact target equality for every record. Evidence therefore remains bound to its recorded profile, platform, architecture, version, core, components, policy, verifier, permissions and ceiling_us. A changed target cannot reuse a matching record.

Offline clean install is represented by clean_install, and offline recovery by offline_recovery where listed. The evaluator checks pass evidence, not procedure wording. Service recovery is represented by resilience plus backup_restore, region_handling, offboarding and online_recovery for PS0.

Minimum rollback evidence is rollback for every profile. PA1 additionally requires rollback_no_grant_restore, PF1 requires rollback_revoked_grants and PT0 requires reversal_no_grant_resurrection. No other profile has an additional rollback-named check. The evaluator does not inspect rollback behavior beyond valid pass evidence.

## Evaluation

evaluate returns the tuple of required checks lacking one valid matching record. Promotion or activation is outside its authority.
