"""Recovery verification for local managed service.

Host contract: host_quiesced(tenant, project) must be live and prove no
workers, no outstanding reservations, and no authority rollback. Store
contract: lock(scope) context, save(scope, record) -> positive seq,
latest(scope) -> (seq, authenticated record) or raises; monotonic latest
and tombstones are enforced by the store. This module exports aggregate
metadata only, never payloads or identifiers, and never restores or deletes.
"""

import contextlib
import hashlib
import os
import pathlib
import sqlite3
import stat
import time

from .service import Service

__all__ = ["Recovery", "RecoveryError"]

_VERSION = 1
_CHUNK = 1 << 20
_MAX_FILE_BYTES = 1 << 30
_MAX_TOTAL_BYTES = 3 << 30
_DATA_FILES = ("queue.sqlite", "journal.sqlite", "inbox.sqlite")
_SIDECARS = ("-wal", "-shm", "-journal")
_QUEUE_VERSION = 1
_REGION_MAX = 256
_ID_MAX = 256
_INBOX_ACTIVE_STATE = 0


class RecoveryError(Exception):
    pass


def _require(condition, reason="fail"):
    if not condition:
        raise RecoveryError(reason)


def _valid_id(value):
    return (type(value) is str and 0 < len(value) <= _ID_MAX
            and all(ord(char) > 32 for char in value))


def _private_regular(path):
    try:
        st = os.lstat(str(path))
    except OSError:
        raise RecoveryError("missing") from None
    _require(stat.S_ISREG(st.st_mode) and st.st_uid == os.geteuid()
             and st.st_nlink == 1 and (st.st_mode & 0o077) == 0,
             "private")
    return st


def _private_dir(path):
    try:
        st = os.lstat(str(path))
    except OSError:
        raise RecoveryError("missing") from None
    _require(stat.S_ISDIR(st.st_mode) and st.st_uid == os.geteuid()
             and (st.st_mode & 0o077) == 0, "private dir")


def _no_sidecars(path):
    base = str(path)
    for suffix in _SIDECARS:
        try:
            os.lstat(base + suffix)
        except FileNotFoundError:
            continue
        except OSError:
            raise RecoveryError("sidecar") from None
        raise RecoveryError("sidecar")


def _project_dir_existing(service, tenant, project):
    root = pathlib.Path(service.root)
    _private_dir(root)
    tenant_dir = root / tenant.encode("utf-8").hex()
    _private_dir(tenant_dir)
    project_dir = tenant_dir / project.encode("utf-8").hex()
    _private_dir(project_dir)
    return project_dir


def _hash_file(path, remaining):
    _no_sidecars(path)
    st = _private_regular(path)
    _require(st.st_size <= remaining and st.st_size <= _MAX_FILE_BYTES,
             "bounded")
    digest = hashlib.sha256()
    total = 0
    try:
        fd = os.open(str(path), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        raise RecoveryError("open") from None
    try:
        opened = os.fstat(fd)
        _require(stat.S_ISREG(opened.st_mode) and opened.st_uid == os.geteuid()
                 and opened.st_nlink == 1
                 and (opened.st_mode & 0o077) == 0, "private")
        _require(opened.st_ino == st.st_ino and opened.st_dev == st.st_dev
                 and opened.st_size == st.st_size, "changed")
        while True:
            chunk = os.read(fd, _CHUNK)
            if not chunk:
                break
            total += len(chunk)
            if total > remaining or total > _MAX_FILE_BYTES:
                raise RecoveryError("bounded")
            digest.update(chunk)
        closed = os.fstat(fd)
        _require(closed.st_ino == st.st_ino and closed.st_dev == st.st_dev
                 and closed.st_size == st.st_size and total == st.st_size,
                 "changed")
    finally:
        os.close(fd)
    return digest.hexdigest(), total


def _ro_connect(path):
    _no_sidecars(path)
    _private_regular(path)
    uri = path.as_uri() + "?mode=ro&immutable=1"
    try:
        return sqlite3.connect(uri, uri=True, isolation_level=None)
    except sqlite3.Error:
        raise RecoveryError("sqlite") from None


def _live_quota(service, tenant, project):
    try:
        quota = service._project_quota(tenant, project)
    except Exception:
        raise RecoveryError("quota") from None
    _require(type(quota) is int and quota >= 0, "quota")
    return quota


def _project_spent(service, tenant, project):
    try:
        spent = service._project_spent(tenant, project)
    except Exception:
        raise RecoveryError("spent") from None
    _require(type(spent) is int and spent >= 0, "spent")
    return spent


def _queue_meta(project_dir, tenant, project, live_quota):
    db = _ro_connect(project_dir / "queue.sqlite")
    try:
        version = db.execute("PRAGMA user_version").fetchone()[0]
        _require(version == _QUEUE_VERSION, "queue schema")
        rows = db.execute(
            "SELECT tenant, project, quota_microusd, next_cursor FROM meta LIMIT 2"
        ).fetchall()
        _require(len(rows) == 1, "queue meta")
        row_tenant, row_project, quota, next_cursor = rows[0]
        _require(row_tenant == tenant and row_project == project, "identity")
        _require(type(quota) is int and quota >= 0
                 and quota == live_quota, "quota")
        _require(type(next_cursor) is int and next_cursor >= 0, "cursor")
        totals = db.execute(
            "SELECT COUNT(*), COALESCE(SUM(cost_microusd), 0) FROM jobs"
        ).fetchone()
        _require(totals is not None, "queue totals")
        jobs = int(totals[0])
        cost = int(totals[1])
        _require(jobs >= 0 and cost >= 0, "queue totals")
        return {
            "next_cursor": next_cursor,
            "quota_microusd": quota,
            "jobs": jobs,
            "cost_microusd": cost,
        }
    except sqlite3.Error:
        raise RecoveryError("queue read") from None
    finally:
        db.close()


def _inbox_meta(project_dir, tenant, project):
    db = _ro_connect(project_dir / "inbox.sqlite")
    try:
        rows = db.execute(
            "SELECT tenant, project, state FROM meta LIMIT 2"
        ).fetchall()
        _require(len(rows) == 1, "inbox meta")
        row_tenant, row_project, state = rows[0]
        _require(row_tenant == tenant and row_project == project, "identity")
        _require(type(state) is int and state == _INBOX_ACTIVE_STATE,
                 "revoked")
        pending = db.execute(
            "SELECT COUNT(*) FROM commands WHERE acked_at IS NULL"
        ).fetchone()[0]
        total = db.execute("SELECT COUNT(*) FROM commands").fetchone()[0]
        return {
            "state": state,
            "pending_commands": int(pending),
            "commands": int(total),
        }
    except sqlite3.Error:
        raise RecoveryError("inbox read") from None
    finally:
        db.close()


def _journal_meta(project_dir, project):
    db = _ro_connect(project_dir / "journal.sqlite")
    try:
        columns = db.execute("PRAGMA table_info(meta)").fetchall()
        _require(len(columns) == 1, "journal meta schema")
        column = columns[0]
        _require(column[1] == "project", "journal meta schema")
        _require(type(column[2]) is str and column[2].upper() == "TEXT",
                 "journal meta schema")
        _require(column[3] == 1, "journal meta schema")
        rows = db.execute("SELECT project FROM meta").fetchall()
        rows = db.execute("SELECT project FROM meta LIMIT 2").fetchall()
        _require(len(rows) == 1, "journal meta")
        _require(rows[0][0] == project, "identity")
        pending = db.execute(
            "SELECT COUNT(*) FROM intents WHERE receipt IS NULL"
        ).fetchone()[0]
        total = db.execute("SELECT COUNT(*) FROM intents").fetchone()[0]
        return {"pending_intents": int(pending), "intents": int(total)}
    except sqlite3.Error:
        raise RecoveryError("journal read") from None
    finally:
        db.close()


def _collect(service, tenant, project, live_quota):
    project_dir = _project_dir_existing(service, tenant, project)
    remaining = _MAX_TOTAL_BYTES
    files = []
    for name in _DATA_FILES:
        path = project_dir / name
        _no_sidecars(path)
        digest, size = _hash_file(path, remaining)
        remaining -= size
        files.append({"name": name, "sha256": digest, "size": size})
    queue = _queue_meta(project_dir, tenant, project, live_quota)
    inbox = _inbox_meta(project_dir, tenant, project)
    journal = _journal_meta(project_dir, project)
    for name in _DATA_FILES:
        _no_sidecars(project_dir / name)
    return {
        "files": files,
        "queue": queue,
        "inbox": inbox,
        "journal": journal,
        "pending": inbox["pending_commands"] + journal["pending_intents"],
    }


def _scope_digest(region, tenant, project):
    digest = hashlib.sha256()
    digest.update(b"recovery-scope-v1\x00")
    digest.update(region.encode("utf-8"))
    digest.update(b"\x00")
    digest.update(tenant.encode("utf-8"))
    digest.update(b"\x00")
    digest.update(project.encode("utf-8"))
    return digest.hexdigest()


def _require_admin(service, credential, tenant, project):
    try:
        result = service._api._authenticate_request(
            credential, tenant, project
        )
    except Exception:
        raise RecoveryError("denied") from None
    _require(isinstance(result, tuple) and len(result) == 2, "denied")
    actor, role = result
    _require(type(actor) is str and role == "admin", "denied")
    return actor


class Recovery:
    """Bounded checkpoint export and restore verification."""

    def __init__(self, service, checkpoint_store, audit, region,
                 host_quiesced):
        if not isinstance(service, Service):
            raise ValueError("service")
        if checkpoint_store is None:
            raise ValueError("checkpoint_store")
        if not callable(audit):
            raise ValueError("audit")
        if not (type(region) is str and 0 < len(region) <= _REGION_MAX):
            raise ValueError("region")
        if not callable(host_quiesced):
            raise ValueError("host_quiesced")
        self._service = service
        self._store = checkpoint_store
        self._audit_fn = audit
        self.region = region
        self._host_quiesced = host_quiesced

    def _audit(self, event):
        record = dict(event)
        record["region"] = self.region
        record["at"] = int(time.time())
        try:
            result = self._audit_fn(record)
        except Exception:
            raise RecoveryError("audit") from None
        _require(result is True, "audit")

    @contextlib.contextmanager
    def _store_lock(self, scope):
        lock = getattr(self._store, "lock", None)
        _require(callable(lock), "lock")
        try:
            manager = lock(scope)
        except Exception:
            raise RecoveryError("lock") from None
        _require(hasattr(manager, "__enter__")
                 and hasattr(manager, "__exit__"), "lock")
        ok = False
        with manager:
            yield
            ok = True
        _require(ok, "lock suppressed")

    def _store_save(self, scope, record):
        save = getattr(self._store, "save", None)
        _require(callable(save), "store")
        try:
            seq = save(scope, record)
        except Exception:
            raise RecoveryError("store") from None
        _require(type(seq) is int and seq > 0, "store")
        return seq

    def _store_latest(self, scope):
        latest = getattr(self._store, "latest", None)
        _require(callable(latest), "store")
        try:
            result = latest(scope)
        except Exception:
            raise RecoveryError("store") from None
        _require(isinstance(result, tuple) and len(result) == 2, "store")
        seq, record = result
        _require(type(seq) is int and seq > 0
                 and isinstance(record, dict), "store")
        return seq, record

    def _require_quiesced(self, tenant, project):
        try:
            result = self._host_quiesced(tenant, project)
        except Exception:
            raise RecoveryError("quiesce") from None
        _require(result is True, "quiesce")

    def checkpoint(self, credential, tenant, project):
        _require(_valid_id(tenant) and _valid_id(project), "id")
        _require_admin(self._service, credential, tenant, project)
        scope = _scope_digest(self.region, tenant, project)
        with self._store_lock(scope):
            with self._service._coordinator_lock(tenant, project):
                _require_admin(self._service, credential, tenant, project)
                self._require_quiesced(tenant, project)
                self._audit({"action": "recovery.checkpoint.start",
                             "scope": scope})
                live_quota = _live_quota(self._service, tenant, project)
                metadata = _collect(
                    self._service, tenant, project, live_quota
                )
                _require(metadata["pending"] == 0, "pending")
                spent = _project_spent(self._service, tenant, project)
                _require(metadata["queue"]["cost_microusd"] == spent,
                         "spent")
                record = {
                    "v": _VERSION,
                    "region": self.region,
                    "scope": scope,
                    "files": metadata["files"],
                    "queue": metadata["queue"],
                    "inbox": metadata["inbox"],
                    "journal": metadata["journal"],
                }
                self._require_quiesced(tenant, project)
                _require_admin(self._service, credential, tenant, project)
                seq = self._store_save(scope, record)
                self._audit({"action": "recovery.checkpoint.done",
                             "scope": scope, "seq": seq})
        self._require_quiesced(tenant, project)
        _require_admin(self._service, credential, tenant, project)
        return seq

    def verify_restore(self, credential, tenant, project):
        _require(_valid_id(tenant) and _valid_id(project), "id")
        _require_admin(self._service, credential, tenant, project)
        scope = _scope_digest(self.region, tenant, project)
        with self._store_lock(scope):
            with self._service._coordinator_lock(tenant, project):
                _require_admin(self._service, credential, tenant, project)
                self._require_quiesced(tenant, project)
                try:
                    retired = self._service._attest_retired_for_backend(
                        tenant, project
                    )
                except Exception:
                    retired = False
                _require(retired is True, "retirement")
                self._audit({"action": "recovery.verify.start",
                             "scope": scope})
                seq, record = self._store_latest(scope)
                _require(record.get("v") == _VERSION, "version")
                _require(record.get("region") == self.region, "region")
                _require(record.get("scope") == scope, "scope")
                live_quota = _live_quota(self._service, tenant, project)
                current = _collect(
                    self._service, tenant, project, live_quota
                )
                _require(current["pending"] == 0, "pending")
                spent = _project_spent(self._service, tenant, project)
                _require(current["queue"]["cost_microusd"] == spent,
                         "spent")
                _require(record.get("files") == current["files"], "tamper")
                _require(record.get("queue") == current["queue"], "tamper")
                _require(record.get("inbox") == current["inbox"], "tamper")
                _require(record.get("journal") == current["journal"],
                         "tamper")
                _require_admin(self._service, credential, tenant, project)
                self._require_quiesced(tenant, project)
                try:
                    retired = self._service._attest_retired_for_backend(
                        tenant, project
                    )
                except Exception:
                    retired = False
                _require(retired is True, "retirement")
                self._audit({"action": "recovery.verify.done",
                             "scope": scope, "seq": seq})
        self._require_quiesced(tenant, project)
        _require_admin(self._service, credential, tenant, project)
        return True
