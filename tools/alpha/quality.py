from collections import namedtuple

Target = namedtuple(
    "Target",
    "profile platform architecture version core components policy verifier "
    "permissions ceiling_us",
)

Record = namedtuple(
    "Record",
    "target check reviewer actor issued expires status evidence measurement",
    defaults=(None,),
)

_CORE_LIMIT = 358400
_IDLE_LIMIT = 8000000

_BASE_CHECKS = (
    "clean_install", "restart", "migration", "removal", "rollback",
    "missing_dependency", "rights", "resilience", "bounded_resources",
)
_LOCAL_MEASURES = ("core_bytes", "first_frame_p95", "idle_peak_bytes")

_PROFILE_CHECKS = {
    "PA0": ("manifest_verify", "uninstall_preserve_exports", "offline_recovery"),
    "PA1": ("trigger_case", "silent_case", "revoke", "restart_state",
            "rollback_no_grant_restore", "offline_recovery"),
    "PA2": ("isolated_operation", "migration_interrupt", "integrity_verify",
            "migration_resume", "purge_preserve_exports", "offline_recovery"),
    "PF0": ("python_sqlite", "queue_without_memory", "cancellation", "answer",
            "recovery", "restart_queue", "uninstall_exports", "queue_exports",
            "offline_recovery", "online_recovery"),
    "PF1": ("python_sqlite", "combined_operation", "interrupted_migration",
            "rollback_revoked_grants", "metrics_captured", "offline_recovery",
            "online_recovery"),
    "PT0": ("terminal_closed", "runner_loss", "authorized_env",
            "manifest_verified", "restart_authorized",
            "reversal_no_grant_resurrection", "online_recovery"),
    "PW0": ("two_accounts_stale_decision", "authorized_env",
            "restart_authorized", "purge_exports", "online_recovery"),
    "PS0": ("backup_restore", "region_handling", "offboarding",
            "authorized_env", "manifest_verified",
            "uninstall_revoked_exports", "online_recovery"),
}

_LOCAL_PROFILES = frozenset(("PA0", "PA1", "PA2", "PF0", "PF1"))
_TEXT_FIELDS = ("platform", "architecture", "version", "policy", "verifier", "permissions")


def _merge(*parts):
    out, seen = [], set()
    for part in parts:
        for item in part:
            if item not in seen:
                seen.add(item)
                out.append(item)
    return tuple(out)


def required(profile):
    if not _is_text(profile) or profile not in _PROFILE_CHECKS:
        raise ValueError("unknown profile")
    parts = [_BASE_CHECKS, _PROFILE_CHECKS[profile]]
    if profile in _LOCAL_PROFILES:
        parts.append(_LOCAL_MEASURES)
    return _merge(*parts)


def _is_int(v):
    return type(v) is int


def _is_text(v):
    return type(v) is str and v.strip() != ""


def _valid_target(t):
    if not isinstance(t, Target):
        return False
    if not _is_text(t.profile) or t.profile not in _PROFILE_CHECKS:
        return False
    for f in _TEXT_FIELDS:
        if not _is_text(getattr(t, f, None)):
            return False
    if not _is_text(t.core):
        return False
    if type(t.components) is not tuple:
        return False
    if not t.components and t.profile != "PA0":
        return False
    ids = set()
    for component in t.components:
        if type(component) is not tuple or len(component) != 2:
            return False
        component_id, component_version = component
        if not _is_text(component_id) or not _is_text(component_version):
            return False
        if component_id in ids:
            return False
        ids.add(component_id)
    return _is_int(t.ceiling_us) and (
        t.ceiling_us > 0 if t.profile in _LOCAL_PROFILES else t.ceiling_us == 0
    )


def _valid_record(record, target, now, check):
    if not _is_text(record.reviewer) or not _is_text(record.actor):
        return False
    if record.reviewer == record.actor:
        return False
    if not _is_int(record.issued) or not _is_int(record.expires):
        return False
    if record.issued < 0 or record.expires < 0:
        return False
    if not (record.issued <= now < record.expires):
        return False
    if record.status != "pass" or not _is_text(record.evidence):
        return False
    measurement = record.measurement
    if measurement is not None and (
        not _is_int(measurement) or measurement <= 0
    ):
        return False
    if check == "first_frame_p95":
        return (
            type(target.profile) is str
            and target.profile in _LOCAL_PROFILES
            and measurement is not None
            and measurement <= target.ceiling_us
        )
    if check == "core_bytes":
        return measurement is not None and measurement < _CORE_LIMIT
    if check == "idle_peak_bytes":
        return measurement is not None and measurement < _IDLE_LIMIT
    return True


def evaluate(target, records, now):
    if not _valid_target(target):
        profile = getattr(target, "profile", None)
        if _is_text(profile) and profile in _PROFILE_CHECKS:
            return required(profile)
        return ("target",)
    if not _is_int(now) or now < 0:
        return required(target.profile)
    checks = required(target.profile)
    check_set = set(checks)
    buckets = {}
    for record in records:
        if not isinstance(record, Record):
            return checks
        if (
            record.target == target
            and type(record.check) is str
            and record.check in check_set
        ):
            buckets.setdefault(record.check, []).append(record)
    failed = []
    for check in checks:
        matches = buckets.get(check, ())
        if len(matches) != 1 or not _valid_record(matches[0], target, now, check):
            failed.append(check)
    return tuple(failed)
