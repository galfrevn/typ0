"""Exchange inert quarantined recipes through a trusted external store."""
from __future__ import annotations
import json
from . import library, sync as sync_mod

_KEYS = {"tenant", "project", "model", "digest", "revision", "payload"}

def _check_scope(t, p, m, d, r):
    if not (sync_mod._token_ok(t) and sync_mod._token_ok(p) and sync_mod._token_ok(m)):
        raise ValueError("scope")
    if not sync_mod._digest_ok(d) or isinstance(r, bool) or not isinstance(r, int) or r < 1:
        raise ValueError("digest or revision")

def _dupe(pairs):
    out = {}
    for k, v in pairs:
        if k in out:
            raise ValueError("duplicate json key")
        out[k] = v
    return out

def _parse_fetch(raw, t, p, m, d, r):
    if not isinstance(raw, str) or len(raw) > library.MAX_BYTES + 4096:
        raise ValueError("fetch bounded str")
    try:
        obj = json.loads(raw, object_pairs_hook=_dupe)
    except Exception:
        raise ValueError("bad fetch json")
    if not isinstance(obj, dict) or set(obj.keys()) != _KEYS:
        raise ValueError("fetch shape")
    if obj["tenant"] != t or obj["project"] != p:
        raise PermissionError("fetch scope mismatch")
    if obj["model"] != m or obj["digest"] != d:
        raise PermissionError("fetch model or digest mismatch")
    rev = obj["revision"]
    if isinstance(rev, bool) or not isinstance(rev, int) or rev != r:
        raise PermissionError("fetch revision mismatch")
    payload = obj["payload"]
    if not isinstance(payload, dict):
        raise ValueError("fetch payload")
    return payload

def _live(host, t, p, d, r):
    if host.authorize(t, p, d, "sync") is not True:
        raise PermissionError("sync not authorized")
    if sync_mod._literal_bool(host.local_revoked(t, p, d), "local_revoked"):
        raise PermissionError("local revoked")
    if sync_mod._literal_bool(host.server_revoked(t, p, d), "server_revoked"):
        raise PermissionError("server revoked")
    rev, state = sync_mod._parse_source(host.live_source(t, p, d), t, p, d)
    if rev != r or state != "quarantined":
        raise PermissionError("live source mismatch")


def _bad_hw(value):
    return isinstance(value, bool) or not isinstance(value, int) or value < 0


def exchange_quarantined(*, tenant_id, project_id, model_id, expected_digest,
                         expected_revision, host, fetch, approve,
                         validator, compatibility_local):
    """Fetch, import and sync one inert payload. Return only Quarantined."""
    _check_scope(tenant_id, project_id, model_id, expected_digest, expected_revision)
    if not (callable(fetch) and callable(approve) and callable(validator)):
        raise TypeError("callbacks required")
    with host._store.transaction():
        _live(host, tenant_id, project_id, expected_digest, expected_revision)
        if approve(
            tenant_id, project_id, model_id, expected_digest, expected_revision
        ) is not True:
            raise PermissionError("exchange not approved")
        hw = host.high_water(tenant_id, project_id, expected_digest)
        if _bad_hw(hw) or hw > expected_revision:
            raise PermissionError("stale high water")
        _live(host, tenant_id, project_id, expected_digest, expected_revision)
        if approve(
            tenant_id, project_id, model_id, expected_digest, expected_revision
        ) is not True:
            raise PermissionError("refresh approval withdrawn")
        raw = fetch(tenant_id, project_id, model_id, expected_digest, expected_revision)
        payload = _parse_fetch(raw, tenant_id, project_id, model_id,
                               expected_digest, expected_revision)
        def confirm(d):
            return d == expected_digest
        def review(d):
            return d == expected_digest and approve(
                tenant_id, project_id, model_id, d, expected_revision) is True
        record = library.import_recipe(
            payload, tenant_id=tenant_id, project_id=project_id,
            validator=validator, compatibility_local=compatibility_local,
            receiving_review=review, host_confirm=confirm,
        )
        if record.digest != expected_digest or record.project_id != project_id:
            raise RuntimeError("imported record mismatch")
        result = host.sync_quarantined(
            record, tenant_id=tenant_id, project_id=project_id, model_id=model_id)
        if result not in ("advanced", "unchanged"):
            raise PermissionError("sync revoked")
        if approve(
            tenant_id, project_id, model_id, expected_digest, expected_revision
        ) is not True:
            raise PermissionError("approval withdrawn")
        _live(host, tenant_id, project_id, expected_digest, expected_revision)
        hw_after = host.high_water(tenant_id, project_id, expected_digest)
        if _bad_hw(hw_after) or hw_after != expected_revision:
            raise RuntimeError("high water mismatch after sync")
        record._exchange = (model_id, expected_revision)
        return record


def read_exchanged(record, *, tenant_id, project_id, model_id, expected_revision,
                   host, approve):
    """Read payload only after per read authorization and live revocation."""
    if not isinstance(record, library.Quarantined):
        raise TypeError("record")
    if record.tenant_id is None or record.tenant_id != tenant_id:
        raise PermissionError("tenant mismatch")
    if record.project_id != project_id:
        raise PermissionError("project mismatch")
    _check_scope(tenant_id, project_id, model_id, record.digest, expected_revision)
    if record._exchange != (model_id, expected_revision):
        raise PermissionError("exchange binding mismatch")
    if not callable(approve):
        raise TypeError("approve required")
    with host._store.transaction():
        if approve(
            tenant_id, project_id, model_id, record.digest, expected_revision
        ) is not True:
            raise PermissionError("read not approved")
        _live(host, tenant_id, project_id, record.digest, expected_revision)
        hw = host.high_water(tenant_id, project_id, record.digest)
        if _bad_hw(hw) or hw != expected_revision:
            raise PermissionError("high water mismatch")
        if sync_mod._literal_bool(
            host.local_revoked(tenant_id, project_id, record.digest), "local_revoked"):
            raise PermissionError("local revoked")
        if sync_mod._literal_bool(
            host.server_revoked(tenant_id, project_id, record.digest), "server_revoked"):
            raise PermissionError("server revoked")
        def authorize_cb(d, p, m):
            return (
                d == record.digest
                and p == project_id
                and m == model_id
                and host.authorize(tenant_id, project_id, d, "sync") is True
            )
        def revoked_cb(d, p, m):
            if d != record.digest:
                return True
            if sync_mod._literal_bool(
                host.local_revoked(tenant_id, project_id, d), "local_revoked"):
                return True
            if sync_mod._literal_bool(
                host.server_revoked(tenant_id, project_id, d), "server_revoked"):
                return True
            _, state = sync_mod._parse_source(
                host.live_source(tenant_id, project_id, d),
                tenant_id, project_id, d)
            return state == "revoked"
        data = library.read_quarantined(
            record, tenant_id=tenant_id, project_id=project_id, model_id=model_id,
            authorize=authorize_cb, is_revoked=revoked_cb,
        )
        if approve(
            tenant_id, project_id, model_id, record.digest, expected_revision
        ) is not True:
            raise PermissionError("post read approval withdrawn")
        _live(host, tenant_id, project_id, record.digest, expected_revision)
        hw_after = host.high_water(tenant_id, project_id, record.digest)
        if _bad_hw(hw_after) or hw_after != expected_revision:
            raise PermissionError("post read high water mismatch")
        if sync_mod._literal_bool(
            host.local_revoked(tenant_id, project_id, record.digest), "local_revoked"):
            raise PermissionError("post read local revoked")
        if sync_mod._literal_bool(
            host.server_revoked(tenant_id, project_id, record.digest), "server_revoked"):
            raise PermissionError("post read server revoked")
        return data
