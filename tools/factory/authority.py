"""Local project authority. Keep this database outside restorable application state."""

import hashlib
import json
import os
import sqlite3
import stat
import time
from contextlib import closing, contextmanager
from dataclasses import astuple
from pathlib import Path

from .policy import Grant, _identifier, _number, require


def _fingerprint(grant):
    return hashlib.sha256(json.dumps(astuple(grant), separators=(",", ":")).encode("ascii")).digest()


def _private(path, kind):
    info = path.lstat()
    if (not kind(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077
            or (kind is stat.S_ISREG and info.st_nlink != 1)):
        raise PermissionError("unsafe_authority_path")


class Authority:
    def __init__(self, path, project_id):
        self.path = Path(path)
        self.project_id = project_id
        if os.name != "posix" or not self.path.is_absolute() or not _identifier(project_id):
            raise PermissionError("invalid_authority")

    @contextmanager
    def _transaction(self):
        _private(self.path.parent, stat.S_ISDIR)
        _private(self.path, stat.S_ISREG)
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=rw", uri=True)) as db, db:
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("PRAGMA synchronous=FULL")
            db.execute("PRAGMA fullfsync=ON")
            db.execute("BEGIN IMMEDIATE")
            yield db

    def initialize(self, owner):
        """Enroll a new installation once, never as a recovery step."""
        if not _identifier(owner):
            raise PermissionError("invalid_owner")
        _private(self.path.parent, stat.S_ISDIR)
        os.close(os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        with self._transaction() as db:
            db.execute("""CREATE TABLE authority (
                project TEXT PRIMARY KEY, owner TEXT NOT NULL, epoch INTEGER NOT NULL,
                active INTEGER NOT NULL CHECK(active IN (0,1)))""")
            db.execute("INSERT INTO authority VALUES (?, ?, 1, 1)", (self.project_id, owner))
            db.execute("""CREATE TABLE grants (
                id TEXT PRIMARY KEY, fingerprint BLOB, retained_object TEXT, revision INTEGER)""")
            db.execute("""CREATE TABLE erasures (
                seq INTEGER PRIMARY KEY, object TEXT NOT NULL, revision INTEGER NOT NULL,
                UNIQUE(object, revision))""")

    def _state(self, db):
        row = db.execute("SELECT owner, epoch, active FROM authority WHERE project=?",
                         (self.project_id,)).fetchone()
        if not row or not _identifier(row[0]) or not _number(row[1], 1) or row[2] not in (0, 1):
            raise PermissionError("invalid_authority")
        return row

    def state(self):
        with self._transaction() as db:
            return self._state(db)

    def _check(self, db, owner, epoch, active=1):
        if (not _identifier(owner) or not _number(epoch, 1)
                or self._state(db) != (owner, epoch, active)):
            raise PermissionError("stale_owner")

    def suspend(self, owner, epoch):
        with self._transaction() as db:
            self._check(db, owner, epoch)
            db.execute("UPDATE authority SET active=0 WHERE project=?", (self.project_id,))

    def transfer(self, owner, epoch, successor, *, retired, reconciled, cleaned_through):
        """An operator confirms retirement and reconciliation after suspension."""
        with self._transaction() as db:
            self._check(db, owner, epoch, active=0)
            latest = db.execute("SELECT coalesce(max(seq), 0) FROM erasures").fetchone()[0]
            if (retired is not True or reconciled is not True or not _identifier(successor)
                    or not _number(cleaned_through) or cleaned_through != latest
                    or not _number(epoch + 1, 1)):
                raise PermissionError("handoff_incomplete")
            db.execute("UPDATE authority SET owner=?, epoch=epoch+1, active=1 WHERE project=?",
                       (successor, self.project_id))
            return epoch + 1

    def _available(self, db, grant):
        if type(grant) is not Grant or grant.scope.project_id != self.project_id:
            raise PermissionError("wrong_project")
        scope = grant.scope
        if scope.purpose != "purge" and db.execute(
                "SELECT 1 FROM erasures WHERE object=? AND revision=?",
                (scope.object_id, scope.revision)).fetchone():
            raise PermissionError("erased")

    def issue(self, owner, epoch, grant):
        with self._transaction() as db:
            self._check(db, owner, epoch)
            self._available(db, grant)
            if grant.epoch != epoch or grant.expires_at <= int(time.time()):
                raise PermissionError("stale_grant")
            scope = grant.scope
            retained = scope.object_id if scope.purpose == "persist" else None
            issued = db.execute("INSERT OR IGNORE INTO grants VALUES (?, ?, ?, ?)",
                                (grant.grant_id, _fingerprint(grant), retained, scope.revision))
            if issued.rowcount != 1:
                raise PermissionError("grant_reused")

    def revoke(self, grant_id):
        """Withdrawal remains possible while admission is suspended."""
        if not _identifier(grant_id):
            raise PermissionError("invalid_grant")
        with self._transaction() as db:
            self._state(db)
            db.execute("""INSERT OR IGNORE INTO erasures(object, revision)
                          SELECT retained_object, revision FROM grants
                          WHERE id=? AND retained_object IS NOT NULL""", (grant_id,))
            db.execute("""INSERT INTO grants(id) VALUES (?)
                          ON CONFLICT(id) DO UPDATE SET fingerprint=NULL""", (grant_id,))

    def erase(self, object_id, revision):
        if not _identifier(object_id) or not _number(revision, 1):
            raise PermissionError("invalid_object")
        with self._transaction() as db:
            self._state(db)
            db.execute("INSERT OR IGNORE INTO erasures(object, revision) VALUES (?, ?)",
                       (object_id, revision))

    def deletions(self, after=0):
        if not _number(after):
            raise PermissionError("invalid_cursor")
        with self._transaction() as db:
            self._state(db)
            return db.execute("""SELECT seq, object, revision FROM erasures
                                 WHERE seq>? ORDER BY seq LIMIT 256""", (after,)).fetchall()

    @contextmanager
    def guard(self, owner, epoch, grant, scope, limits, *dependencies):
        """Serialize the final effect boundary with suspension and withdrawal."""
        with self._transaction() as db:
            self._check(db, owner, epoch)
            checks = ((grant, scope, limits), *dependencies)
            for grant, _, _ in checks:
                self._available(db, grant)
                issued = db.execute("SELECT fingerprint FROM grants WHERE id=?",
                                    (grant.grant_id,)).fetchone()
                if issued != (_fingerprint(grant),):
                    raise PermissionError("unissued_or_revoked")
            now = int(time.time())
            for grant, scope, limits in checks:
                require(grant, scope, epoch=epoch, now=now, limits=limits, revoked=False)
            yield
