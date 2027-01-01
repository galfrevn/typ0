"""Private SQLite local authority for one operator.

This store holds tombstones and high water outside project backups. It has no
network, shell, secret, or package access. Public digest publication requires
trusted authorization. Revisions and revocations are monotonic forever.
"""

from __future__ import annotations

import os
import sqlite3
import stat
import threading
from contextlib import contextmanager

from . import library, sync as sync_mod

_LOCK_TIMEOUT = 10.0


def _nonneg_int(value, name):
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(name)
    return value


def _pos_int(value, name):
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(name)
    return value


def _validate_scope(tenant_id, project_id, digest):
    if not sync_mod._token_ok(tenant_id) or not sync_mod._token_ok(project_id):
        raise ValueError("tenant or project id")
    if not sync_mod._digest_ok(digest):
        raise ValueError("digest")


def _check_file_stat(st):
    if not stat.S_ISREG(st.st_mode):
        raise ValueError("regular file required")
    if st.st_uid != os.getuid():
        raise ValueError("file must be user owned")
    if stat.S_IMODE(st.st_mode) != 0o600:
        raise ValueError("file mode must be 0600")
    if st.st_nlink != 1:
        raise ValueError("single link required")


def _validate_path(path):
    if not isinstance(path, str) or not path:
        raise ValueError("durable file path required")
    if path.startswith("file:"):
        raise ValueError("uri path forbidden")
    if not os.path.isabs(path):
        raise ValueError("absolute path required")
    if os.path.realpath(path) != path:
        raise ValueError("canonical path required")
    parent = os.path.dirname(path)
    if not parent or os.path.realpath(parent) != parent:
        raise ValueError("canonical parent required")
    try:
        pst = os.lstat(parent)
    except OSError as exc:
        raise ValueError("parent directory required") from exc
    if not stat.S_ISDIR(pst.st_mode):
        raise ValueError("parent must be directory")
    if pst.st_uid != os.getuid():
        raise ValueError("parent must be user owned")
    if stat.S_IMODE(pst.st_mode) != 0o700:
        raise ValueError("parent must be 0700")
    try:
        st = os.lstat(path)
    except OSError as exc:
        raise ValueError("existing store file required") from exc
    if stat.S_ISLNK(st.st_mode):
        raise ValueError("symlink forbidden")
    _check_file_stat(st)


class LocalSyncStore:
    """One operator's private durable authority store."""

    def __init__(self, path, *, authorize):
        if not callable(authorize):
            raise TypeError("authorize callback required")
        self._authorize_cb = authorize
        self._lock = threading.RLock()
        self._tx_depth = 0

        _validate_path(path)
        flags = os.O_RDWR
        if hasattr(os, "O_NOFOLLOW"):
            flags |= os.O_NOFOLLOW
        if hasattr(os, "O_CLOEXEC"):
            flags |= os.O_CLOEXEC
        try:
            fd = os.open(path, flags)
        except OSError as exc:
            raise ValueError("existing store file required") from exc
        try:
            fst = os.fstat(fd)
        finally:
            os.close(fd)
        _check_file_stat(fst)

        self._conn = sqlite3.connect(
            path, isolation_level=None, timeout=10.0, check_same_thread=False
        )
        self._conn.execute("PRAGMA journal_mode=DELETE")
        self._conn.execute("PRAGMA synchronous=FULL")
        self._conn.execute("PRAGMA foreign_keys=ON")
        self._init_schema()

    def _init_schema(self):
        with self.transaction():
            self._conn.execute(
                "CREATE TABLE IF NOT EXISTS authority ("
                "tenant TEXT NOT NULL CHECK(length(tenant) BETWEEN 1 AND 64),"
                "project TEXT NOT NULL CHECK(length(project) BETWEEN 1 AND 64),"
                "digest TEXT NOT NULL CHECK(length(digest)=64),"
                "revision INTEGER NOT NULL DEFAULT 0 CHECK(revision>=0),"
                "local_revoked INTEGER NOT NULL DEFAULT 0 CHECK(local_revoked IN (0,1)),"
                "server_revoked INTEGER NOT NULL DEFAULT 0 CHECK(server_revoked IN (0,1)),"
                "PRIMARY KEY (tenant, project, digest))"
            )
            self._conn.execute(
                "CREATE TRIGGER IF NOT EXISTS authority_no_delete "
                "BEFORE DELETE ON authority BEGIN "
                "SELECT RAISE(ABORT, 'delete forbidden'); END"
            )
            self._conn.execute(
                "CREATE TRIGGER IF NOT EXISTS authority_monotonic "
                "BEFORE UPDATE ON authority WHEN "
                "NEW.revision < OLD.revision OR "
                "(OLD.local_revoked = 1 AND NEW.local_revoked = 0) OR "
                "(OLD.server_revoked = 1 AND NEW.server_revoked = 0) "
                "BEGIN SELECT RAISE(ABORT, 'monotonic violation'); END"
            )

    @contextmanager
    def _locked(self):
        if not self._lock.acquire(timeout=_LOCK_TIMEOUT):
            raise TimeoutError("authority lock wait exceeded")
        try:
            yield
        finally:
            self._lock.release()

    @contextmanager
    def transaction(self):
        """Serialize and hold the SQLite write lock for the full sync."""
        with self._locked():
            if self._tx_depth:
                self._tx_depth += 1
                try:
                    yield self
                finally:
                    self._tx_depth -= 1
                return
            self._conn.execute("BEGIN IMMEDIATE")
            self._tx_depth = 1
            try:
                yield self
            except BaseException:
                self._conn.execute("ROLLBACK")
                raise
            else:
                try:
                    self._conn.execute("COMMIT")
                except BaseException:
                    self._conn.execute("ROLLBACK")
                    raise
            finally:
                self._tx_depth = 0

    def authorize(self, tenant_id, project_id, digest, action):
        _validate_scope(tenant_id, project_id, digest)
        if action not in ("sync", "revoke"):
            raise ValueError("action")
        return self._authorize_cb(tenant_id, project_id, digest, action)

    def high_water(self, tenant_id, project_id, digest):
        _validate_scope(tenant_id, project_id, digest)
        with self._locked():
            row = self._conn.execute(
                "SELECT revision FROM authority "
                "WHERE tenant=? AND project=? AND digest=?",
                (tenant_id, project_id, digest),
            ).fetchone()
        return 0 if row is None else int(row[0])

    def local_revoked(self, tenant_id, project_id, digest):
        _validate_scope(tenant_id, project_id, digest)
        with self._locked():
            row = self._conn.execute(
                "SELECT local_revoked FROM authority "
                "WHERE tenant=? AND project=? AND digest=?",
                (tenant_id, project_id, digest),
            ).fetchone()
        return False if row is None else bool(row[0])

    def server_revoked(self, tenant_id, project_id, digest):
        _validate_scope(tenant_id, project_id, digest)
        with self._locked():
            row = self._conn.execute(
                "SELECT server_revoked FROM authority "
                "WHERE tenant=? AND project=? AND digest=?",
                (tenant_id, project_id, digest),
            ).fetchone()
        return False if row is None else bool(row[0])

    def advance_high_water_exact(
        self, tenant_id, project_id, digest, expected, revision
    ):
        _validate_scope(tenant_id, project_id, digest)
        _nonneg_int(expected, "expected revision")
        _pos_int(revision, "revision")
        if revision <= expected:
            return False
        with self.transaction():
            row = self._conn.execute(
                "SELECT revision, server_revoked FROM authority "
                "WHERE tenant=? AND project=? AND digest=?",
                (tenant_id, project_id, digest),
            ).fetchone()
            if row is None:
                if expected != 0:
                    return False
                self._conn.execute(
                    "INSERT INTO authority"
                    "(tenant, project, digest, revision, local_revoked, server_revoked) "
                    "VALUES (?, ?, ?, ?, 0, 0)",
                    (tenant_id, project_id, digest, revision),
                )
                return True
            current = int(row[0])
            server_rev = bool(row[1])
            if current != expected:
                if expected == 0 and current == revision and server_rev:
                    return True
                return False
            cur = self._conn.execute(
                "UPDATE authority SET revision=? "
                "WHERE tenant=? AND project=? AND digest=? AND revision=?",
                (revision, tenant_id, project_id, digest, expected),
            )
            return cur.rowcount == 1

    def revoke_exact(
        self,
        tenant_id,
        project_id,
        digest,
        expected_revision,
        *,
        live_recheck=None,
    ):
        _validate_scope(tenant_id, project_id, digest)
        _pos_int(expected_revision, "expected revision")
        with self.transaction():
            row = self._conn.execute(
                "SELECT revision, local_revoked, server_revoked FROM authority "
                "WHERE tenant=? AND project=? AND digest=?",
                (tenant_id, project_id, digest),
            ).fetchone()
            if row is None:
                if live_recheck is None or not live_recheck(
                    tenant_id, project_id, digest, expected_revision
                ):
                    return False
                self._conn.execute(
                    "INSERT INTO authority"
                    "(tenant, project, digest, revision, local_revoked, server_revoked) "
                    "VALUES (?, ?, ?, ?, 0, 1)",
                    (tenant_id, project_id, digest, expected_revision),
                )
                return True
            current = int(row[0])
            local_rev = bool(row[1])
            server_rev = bool(row[2])
            if server_rev:
                return False
            if local_rev:
                if expected_revision < current:
                    return False
                cur = self._conn.execute(
                    "UPDATE authority SET server_revoked=1 "
                    "WHERE tenant=? AND project=? AND digest=? AND server_revoked=0",
                    (tenant_id, project_id, digest),
                )
                return cur.rowcount == 1
            if expected_revision <= current:
                return False
            if live_recheck is None or not live_recheck(
                tenant_id, project_id, digest, expected_revision
            ):
                return False
            cur = self._conn.execute(
                "UPDATE authority SET server_revoked=1 "
                "WHERE tenant=? AND project=? AND digest=? "
                "AND server_revoked=0 AND local_revoked=0",
                (tenant_id, project_id, digest),
            )
            return cur.rowcount == 1

    def web_admin_revoke(self, tenant_id, project_id, digest, expected_revision):
        """Atomic admin revoke at the exact current revision."""
        _validate_scope(tenant_id, project_id, digest)
        _pos_int(expected_revision, "expected revision")
        if self.authorize(tenant_id, project_id, digest, "revoke") is not True:
            raise PermissionError("revoke not authorized")
        with self.transaction():
            row = self._conn.execute(
                "SELECT revision, local_revoked, server_revoked FROM authority "
                "WHERE tenant=? AND project=? AND digest=?",
                (tenant_id, project_id, digest),
            ).fetchone()
            if row is None:
                return False
            current = int(row[0])
            if current != expected_revision:
                return False
            if bool(row[1]) and bool(row[2]):
                return False
            cur = self._conn.execute(
                "UPDATE authority SET local_revoked=1, server_revoked=1 "
                "WHERE tenant=? AND project=? AND digest=? AND revision=? "
                "AND (local_revoked=0 OR server_revoked=0)",
                (tenant_id, project_id, digest, expected_revision),
            )
            changed = cur.rowcount == 1
            if changed and self.authorize(
                tenant_id, project_id, digest, "revoke"
            ) is not True:
                raise PermissionError("late revoke authorization withdrawn")
            return changed

    def close(self):
        with self._locked():
            self._conn.close()


class OperatorHost:
    """Host ABI adapter for one operator store."""

    def __init__(self, store, *, live_source):
        if not isinstance(store, LocalSyncStore):
            raise TypeError("store")
        if not callable(live_source):
            raise TypeError("live_source callback required")
        self._store = store
        self._live_source = live_source

    def _recheck_revoked(self, tenant_id, project_id, digest, expected_revision):
        try:
            raw = self._live_source(tenant_id, project_id, digest)
            rev, state = sync_mod._parse_source(
                raw, tenant_id, project_id, digest
            )
        except Exception:
            return False
        return rev == expected_revision and state == "revoked"

    def live_source(self, tenant_id, project_id, digest):
        return self._live_source(tenant_id, project_id, digest)

    def authorize(self, tenant_id, project_id, digest, action):
        return self._store.authorize(
            tenant_id, project_id, digest, action
        )

    def local_revoked(self, tenant_id, project_id, digest):
        return self._store.local_revoked(tenant_id, project_id, digest)

    def server_revoked(self, tenant_id, project_id, digest):
        return self._store.server_revoked(tenant_id, project_id, digest)

    def high_water(self, tenant_id, project_id, digest):
        return self._store.high_water(tenant_id, project_id, digest)

    def advance_high_water_exact(
        self, tenant_id, project_id, digest, expected, revision
    ):
        return self._store.advance_high_water_exact(
            tenant_id, project_id, digest, expected, revision
        )

    def revoke_exact(self, tenant_id, project_id, digest, expected_revision):
        return self._store.revoke_exact(
            tenant_id,
            project_id,
            digest,
            expected_revision,
            live_recheck=self._recheck_revoked,
        )

    def sync_quarantined(self, record, *, tenant_id, project_id, model_id):
        with self._store.transaction():
            result = sync_mod.sync_quarantined(
                record,
                tenant_id=tenant_id,
                project_id=project_id,
                model_id=model_id,
                host=self,
            )
            action = "revoke" if result == "revoked" else "sync"
            if self.authorize(
                tenant_id, project_id, record.digest, action
            ) is not True:
                raise PermissionError("late authorization withdrawn")
            return result

    def publish_quarantined_digest(self, record, *, tenant_id, project_id):
        _validate_scope(tenant_id, project_id, getattr(record, "digest", ""))
        if not isinstance(record, library.Quarantined):
            raise TypeError("record must be Quarantined")
        if record.project_id != project_id:
            raise PermissionError("project mismatch")
        if record.tenant_id is None or record.tenant_id != tenant_id:
            raise PermissionError("tenant mismatch")
        digest = record.digest
        with self._store.transaction():
            if self._store.local_revoked(tenant_id, project_id, digest):
                raise PermissionError("locally revoked")
            if self._store.server_revoked(tenant_id, project_id, digest):
                raise PermissionError("server revoked")
            raw = self._live_source(tenant_id, project_id, digest)
            revision, state = sync_mod._parse_source(
                raw, tenant_id, project_id, digest
            )
            high = self._store.high_water(tenant_id, project_id, digest)
            if revision != high:
                raise PermissionError("live source revision does not match high water")
            if state != "quarantined":
                raise PermissionError("live source revoked")
            if self.authorize(
                tenant_id, project_id, digest, "sync"
            ) is not True:
                raise PermissionError("publish not authorized")
            return digest
