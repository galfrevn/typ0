"""Sync one inert quarantined recipe record with an external team source.

No permission, evidence, payload export, or delivery is created. Returned
values are only "advanced", "unchanged", and "revoked". Any exception,
disconnect, non literal True, or unexpected host value fails closed.

host ABI:
  live_source(tenant_id, project_id, digest) -> str
    Live trusted external read. JSON object with exact keys "tenant",
    "project", "digest", "revision", "state". revision is an integer >= 1.
    state is "quarantined" or "revoked". Client data is not authoritative.
  authorize(tenant_id, project_id, digest, action) -> bool
    Live recheck. action is "sync" or "revoke". Must return literal True.
  local_revoked(tenant_id, project_id, digest) -> bool
    Durable local revocation. Literal bool only.
  server_revoked(tenant_id, project_id, digest) -> bool
    Durable permanent external revocation. Literal bool only.
  high_water(tenant_id, project_id, digest) -> int
    Durable external high water revision. Integer >= 0.
  advance_high_water_exact(tenant_id, project_id, digest, expected, revision) -> bool
    Atomic durable compare and set. Literal True only.
  revoke_exact(tenant_id, project_id, digest, expected_revision) -> bool
    Atomic server permanent revoke only at the exact current server revision.
    Literal True only. Disconnect or ambiguity fails closed.

Records are keyed by exact tenant_id, project_id, digest. Stale revisions,
conflicting state at the same revision, and active source against permanent
revocation are rejected. Local revocation is forced onto the server when its
exact revision is accepted. No payload is returned.
Callers must serialize host access throughout. No untrusted external inputs
may interleave, and a dedicated authority transaction is required.
"""

from __future__ import annotations

import json

from . import library


def _token_ok(value):
    if not isinstance(value, str) or not (1 <= len(value) <= 64):
        return False
    for ch in value:
        o = ord(ch)
        if not ((48 <= o <= 57) or (97 <= o <= 122) or ch in ("_", "-")):
            return False
    return True


def _digest_ok(value):
    if not isinstance(value, str) or len(value) != 64:
        return False
    for ch in value:
        if not (("0" <= ch <= "9") or ("a" <= ch <= "f")):
            return False
    return True


def _literal_bool(value, name):
    if not isinstance(value, bool):
        raise RuntimeError("%s returned non bool" % name)
    return value


def _no_dup_pairs(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise ValueError("duplicate json key")
        out[key] = value
    return out


def _parse_source(raw, tenant_id, project_id, digest):
    if not isinstance(raw, str) or len(raw) > 4096:
        raise ValueError("source must be bounded str")
    try:
        obj = json.loads(raw, object_pairs_hook=_no_dup_pairs)
    except Exception:
        raise ValueError("bad source json")
    if not isinstance(obj, dict):
        raise ValueError("source must be object")
    if set(obj.keys()) != {"tenant", "project", "digest", "revision", "state"}:
        raise ValueError("source shape")
    if obj["tenant"] != tenant_id or obj["project"] != project_id:
        raise PermissionError("source tenant or project mismatch")
    if obj["digest"] != digest:
        raise PermissionError("source digest mismatch")
    revision = obj["revision"]
    if isinstance(revision, bool) or not isinstance(revision, int) or revision < 1:
        raise ValueError("source revision")
    state = obj["state"]
    if state not in ("quarantined", "revoked"):
        raise ValueError("source state")
    return revision, state


def sync_quarantined(record, *, tenant_id, project_id, model_id, host):
    """Sync one Quarantined record without granting or delivering anything."""
    for name in (
        "live_source", "authorize", "local_revoked", "server_revoked",
        "high_water", "advance_high_water_exact", "revoke_exact",
    ):
        if not callable(getattr(host, name, None)):
            raise TypeError("host ABI missing %s" % name)

    if not _token_ok(tenant_id) or not _token_ok(project_id):
        raise ValueError("tenant or project id")
    if not _token_ok(model_id):
        raise ValueError("model id")
    if not isinstance(record, library.Quarantined):
        raise TypeError("record must be Quarantined")
    if record.project_id != project_id:
        raise PermissionError("project mismatch")
    if record.tenant_id is None or record.tenant_id != tenant_id:
        raise PermissionError("tenant mismatch")
    digest = record.digest
    if not _digest_ok(digest):
        raise ValueError("digest")

    if host.authorize(tenant_id, project_id, digest, "sync") is not True:
        raise PermissionError("sync not authorized")

    raw = host.live_source(tenant_id, project_id, digest)
    revision, source_state = _parse_source(raw, tenant_id, project_id, digest)

    high = host.high_water(tenant_id, project_id, digest)
    if isinstance(high, bool) or not isinstance(high, int) or high < 0:
        raise RuntimeError("bad high water")
    if revision < high:
        raise RuntimeError("stale source revision")

    local = _literal_bool(
        host.local_revoked(tenant_id, project_id, digest), "local_revoked"
    )
    server = _literal_bool(
        host.server_revoked(tenant_id, project_id, digest), "server_revoked"
    )

    if source_state == "quarantined" and server:
        raise PermissionError("active source against permanent revocation")

    effective_revoked = local or source_state == "revoked"

    if effective_revoked:
        if host.authorize(tenant_id, project_id, digest, "revoke") is not True:
            raise PermissionError("revoke not authorized")

    if revision == high:
        if source_state == "revoked" and not server and not local:
            raise RuntimeError("conflicting state at same revision")

    if source_state == "quarantined" and not local and not server:
        def authorize_callback(d, p, m):
            if host.authorize(tenant_id, project_id, d, "sync") is not True:
                raise PermissionError("sync not authorized")
            return True

        def revoked_callback(d, p, m):
            if _literal_bool(
                host.local_revoked(tenant_id, project_id, d), "local_revoked"
            ):
                return True
            if _literal_bool(
                host.server_revoked(tenant_id, project_id, d), "server_revoked"
            ):
                return True
            _, live_state = _parse_source(
                host.live_source(tenant_id, project_id, d),
                tenant_id,
                project_id,
                d,
            )
            return live_state == "revoked"

        library.read_quarantined(
            record,
            project_id=project_id,
            model_id=model_id,
            authorize=authorize_callback,
            is_revoked=revoked_callback,
            tenant_id=tenant_id,
        )

    if effective_revoked and not server:
        if host.revoke_exact(
            tenant_id, project_id, digest, revision
        ) is not True:
            raise RuntimeError("atomic revoke failed or ambiguous")

    if revision > high:
        if host.advance_high_water_exact(
            tenant_id, project_id, digest, high, revision
        ) is not True:
            raise RuntimeError("high water conflict or ambiguous")
        high_after = host.high_water(tenant_id, project_id, digest)
        if (
            isinstance(high_after, bool)
            or not isinstance(high_after, int)
            or high_after < 0
        ):
            raise RuntimeError("bad high water after advance")
        if high_after != revision:
            raise RuntimeError("stale or conflicting authority after high water change")

    if effective_revoked:
        return "revoked"

    if host.authorize(tenant_id, project_id, digest, "sync") is not True:
        raise PermissionError("sync not authorized on final recheck")

    final_revision, final_state = _parse_source(
        host.live_source(tenant_id, project_id, digest),
        tenant_id,
        project_id,
        digest,
    )
    if final_state == "revoked":
        raise PermissionError("live source revoked on final recheck")
    if final_revision != revision:
        raise RuntimeError("source revision changed on final recheck")

    if _literal_bool(
        host.server_revoked(tenant_id, project_id, digest), "server_revoked"
    ):
        raise PermissionError("server revoked on final recheck")

    if revision == high:
        return "unchanged"
    return "advanced"
