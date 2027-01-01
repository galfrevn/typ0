"""Durable retirement record for one verified snapshot per authority epoch.

Synchronous trusted use only under the external authority lock. No rollback protection.
"""

import os
import sqlite3
import stat

from contextlib import closing
from contextlib import contextmanager

from . import docker
from .authority import _root
from .authority import _reconcile
from .runners import LeaseGrant
from .runners import Rejected

_MAX = (1 << 63) - 1
_HEX = "0123456789abcdef"

_CREATE = (
    "CREATE TABLE retirement("
    "singleton INTEGER PRIMARY KEY CHECK(singleton=1),"
    "epoch INTEGER NOT NULL CHECK(epoch>=1 AND epoch<=9223372036854775807),"
    "stage TEXT NOT NULL CHECK(stage IN('intent','created')),"
    "lease_id TEXT NOT NULL,"
    "image_id TEXT NOT NULL,"
    "name TEXT NOT NULL,"
    "owner TEXT NOT NULL,"
    "cid TEXT,"
    "retired INTEGER NOT NULL CHECK(retired IN(0,1)),"
    "CHECK(stage<>'intent' OR (cid IS NULL AND retired=0)),"
    "CHECK(stage<>'created' OR cid IS NOT NULL)"
    ")"
)


def _hex(value, length):
    return (
        type(value) is str
        and len(value) == length
        and all(c in _HEX for c in value)
    )


def _epoch(value):
    if type(value) is not int or value < 1 or value > _MAX:
        raise Rejected("epoch")
    return value


def _lease(value):
    if not _hex(value, 64):
        raise Rejected("lease")
    return value


def _cid(value):
    if not _hex(value, 64):
        raise Rejected("cid")
    return value


def _owner(value):
    if not _hex(value, 32):
        raise Rejected("owner")
    return value


def _image(value):
    if not docker._pinned(value):
        raise Rejected("image")
    return value


def _name(value, owner):
    if type(value) is not str or value != "verify-" + owner:
        raise Rejected("name")
    return value


def _check_root(root):
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    try:
        fd = os.open(root, flags)
    except OSError as e:
        raise Rejected("root") from e
    try:
        st = os.fstat(fd)
        if (
            not stat.S_ISDIR(st.st_mode)
            or st.st_uid != os.geteuid()
            or stat.S_IMODE(st.st_mode) != 0o700
        ):
            raise Rejected("root mode")
    finally:
        os.close(fd)


def _db_path(root):
    path = os.path.join(root, "retirement.db")
    flags = os.O_RDWR | os.O_NOFOLLOW | os.O_CLOEXEC
    try:
        fd = os.open(path, flags)
    except OSError as e:
        raise Rejected("db") from e
    try:
        st = os.fstat(fd)
        if (
            not stat.S_ISREG(st.st_mode)
            or st.st_nlink != 1
            or st.st_uid != os.geteuid()
            or stat.S_IMODE(st.st_mode) != 0o600
        ):
            raise Rejected("db mode")
    finally:
        os.close(fd)
    return path


def _prepare(db):
    try:
        row = db.execute("PRAGMA journal_mode").fetchone()
        if not row or str(row[0]).lower() != "delete":
            raise Rejected("journal")
        db.execute("PRAGMA synchronous=FULL")
        row = db.execute("PRAGMA synchronous").fetchone()
        if not row or row[0] != 2:
            raise Rejected("sync")
    except sqlite3.Error as e:
        raise Rejected("sqlite") from e


@contextmanager
def _transaction(root):
    root = _root(root)
    _check_root(root)
    path = _db_path(root)
    try:
        db = sqlite3.connect(path, timeout=0)
    except sqlite3.Error as e:
        raise Rejected("sqlite") from e
    with closing(db):
        try:
            with db:
                _prepare(db)
                db.execute("BEGIN IMMEDIATE")
                yield db
        except sqlite3.Error as e:
            raise Rejected("sqlite") from e


def _schema(db):
    rows = db.execute("SELECT type,name,sql FROM sqlite_master").fetchall()
    if (
        len(rows) != 1
        or rows[0][0] != "table"
        or rows[0][1] != "retirement"
        or rows[0][2] != _CREATE
    ):
        raise Rejected("schema")


def _state(db):
    rows = db.execute(
        "SELECT singleton,epoch,stage,lease_id,image_id,name,owner,cid,retired "
        "FROM retirement"
    ).fetchall()
    if not rows:
        return None
    if len(rows) != 1:
        raise Rejected("state")
    (
        singleton,
        epoch,
        stage,
        lease_id,
        image_id,
        name,
        owner,
        cid,
        retired,
    ) = rows[0]
    if type(singleton) is not int or singleton != 1:
        raise Rejected("state")
    _epoch(epoch)
    if stage not in ("intent", "created"):
        raise Rejected("state")
    if not _hex(lease_id, 64):
        raise Rejected("state")
    if not docker._pinned(image_id):
        raise Rejected("state")
    if not _hex(owner, 32):
        raise Rejected("state")
    if type(name) is not str or name != "verify-" + owner:
        raise Rejected("state")
    if type(retired) is not int or retired not in (0, 1):
        raise Rejected("state")
    if stage == "intent":
        if cid is not None or retired != 0:
            raise Rejected("state")
    else:
        if not _hex(cid, 64):
            raise Rejected("state")
    return epoch, stage, lease_id, image_id, name, owner, cid, retired


def initialize(root):
    """Create a new empty retirement database."""
    root = _root(root)
    _check_root(root)
    path = os.path.join(root, "retirement.db")
    flags = os.O_CREAT | os.O_EXCL | os.O_RDWR | os.O_NOFOLLOW | os.O_CLOEXEC
    try:
        fd = os.open(path, flags, 0o600)
    except OSError as e:
        raise Rejected("db") from e
    try:
        os.fchmod(fd, 0o600)
    except OSError as e:
        raise Rejected("db mode") from e
    finally:
        os.close(fd)
    with _transaction(root) as db:
        db.execute(_CREATE)


class Retirement:
    """Durable retirement state for one snapshot image."""

    def __init__(self, root, image_id):
        self._root = _root(root)
        _check_root(self._root)
        self._image = _image(image_id)

    def record(self, stage, grant, image_id, name, owner, cid):
        """Record an intent or create transition for a verified grant."""
        if type(stage) is not str or stage not in ("intent", "created"):
            raise Rejected("stage")
        if type(grant) is not LeaseGrant:
            raise Rejected("grant")
        try:
            lease_id = _lease(grant.lease_id)
            epoch = _epoch(grant.epoch)
        except AttributeError as e:
            raise Rejected("grant") from e
        image = _image(image_id)
        if image != self._image:
            raise Rejected("image")
        owner = _owner(owner)
        name = _name(name, owner)
        if stage == "intent":
            if cid is not None:
                raise Rejected("cid")
            cid_value = None
        else:
            cid_value = _cid(cid)

        with _transaction(self._root) as db:
            _schema(db)
            state = _state(db)
            if state is None:
                if stage != "intent":
                    raise Rejected("intent")
                db.execute(
                    "INSERT INTO retirement("
                    "singleton,epoch,stage,lease_id,image_id,name,owner,cid,retired"
                    ") VALUES(1,?,'intent',?,?,?,?,NULL,0)",
                    (epoch, lease_id, image, name, owner),
                )
            else:
                (
                    s_epoch,
                    s_stage,
                    s_lease,
                    s_image,
                    s_name,
                    s_owner,
                    s_cid,
                    s_retired,
                ) = state
                if stage == "intent":
                    if s_retired != 1 or epoch <= s_epoch:
                        raise Rejected("intent")
                    cur = db.execute(
                        "UPDATE retirement SET epoch=?,stage='intent',lease_id=?,"
                        "image_id=?,name=?,owner=?,cid=NULL,retired=0 "
                        "WHERE singleton=1",
                        (epoch, lease_id, image, name, owner),
                    )
                    if cur.rowcount != 1:
                        raise Rejected("state")
                else:
                    if (
                        s_stage != "intent"
                        or s_epoch != epoch
                        or s_lease != lease_id
                        or s_image != image
                        or s_name != name
                        or s_owner != owner
                    ):
                        raise Rejected("created")
                    cur = db.execute(
                        "UPDATE retirement SET stage='created',cid=?,retired=0 "
                        "WHERE singleton=1 AND epoch=? AND stage='intent'",
                        (cid_value, epoch),
                    )
                    if cur.rowcount != 1:
                        raise Rejected("state")
        return True

    def reconcile_created(self, epoch, cid, authorize, verify_quiescent):
        """Confirm one pending intent as created using trusted evidence."""
        epoch = _epoch(epoch)
        cid = _cid(cid)
        if not callable(authorize) or not callable(verify_quiescent):
            raise Rejected("callback")

        def callback(current):
            if type(current) is not int or current != epoch:
                raise Rejected("epoch")
            pid = os.getpid()
            with _transaction(self._root) as db:
                _schema(db)
                state = _state(db)
                if state is None:
                    raise Rejected("record")
                (
                    s_epoch,
                    s_stage,
                    s_lease,
                    s_image,
                    s_name,
                    s_owner,
                    _s_cid,
                    _s_retired,
                ) = state
                if s_epoch != current or s_stage != "intent":
                    raise Rejected("intent")
                if s_image != self._image:
                    raise Rejected("image")
                if verify_quiescent(current) is not True:
                    raise Rejected("quiescent")
                if os.getpid() != pid:
                    raise Rejected("fork")
                if authorize(
                    current,
                    s_lease,
                    s_image,
                    s_name,
                    s_owner,
                    cid,
                ) is not True:
                    raise Rejected("authorize")
                if os.getpid() != pid:
                    raise Rejected("fork")
                if docker.confirm_snapshot(
                    s_image,
                    s_name,
                    s_owner,
                    cid,
                ) is not True:
                    raise Rejected("confirm")
                if os.getpid() != pid:
                    raise Rejected("fork")
                cur = db.execute(
                    "UPDATE retirement SET stage='created',cid=? "
                    "WHERE singleton=1 AND epoch=? AND stage='intent' "
                    "AND cid IS NULL AND retired=0",
                    (cid, current),
                )
                if cur.rowcount != 1:
                    raise Rejected("state")
            return True

        if _reconcile(self._root, callback) is not True:
            raise Rejected("reconcile")
        return True

    def retire(self, epoch, verify_quiescent):
        """Reverify and mark a recorded created container retired."""
        epoch = _epoch(epoch)
        if not callable(verify_quiescent):
            raise Rejected("callback")
        with _transaction(self._root) as db:
            _schema(db)
            state = _state(db)
            if state is None:
                raise Rejected("record")
            (
                s_epoch,
                s_stage,
                s_lease,
                s_image,
                s_name,
                s_owner,
                s_cid,
                s_retired,
            ) = state
            if s_epoch != epoch:
                raise Rejected("epoch")
            if s_stage != "created" or s_cid is None:
                raise Rejected("record")
            if s_image != self._image:
                raise Rejected("image")
            pid = os.getpid()
            if verify_quiescent(epoch) is not True:
                raise Rejected("quiescent")
            if os.getpid() != pid:
                raise Rejected("fork")
            evidence = docker.retire_snapshot(s_image, s_name, s_owner, s_cid)
            if os.getpid() != pid:
                raise Rejected("fork")
            if (
                type(evidence) is not dict
                or len(evidence) != 5
                or set(evidence)
                != {"container_id", "name", "owner", "verified", "absent"}
                or evidence["container_id"] != s_cid
                or evidence["name"] != s_name
                or evidence["owner"] != s_owner
                or evidence["verified"] is not True
                or evidence["absent"] is not True
            ):
                raise Rejected("evidence")
            cur = db.execute(
                "UPDATE retirement SET retired=1 "
                "WHERE singleton=1 AND epoch=? AND stage='created' "
                "AND cid IS NOT NULL",
                (epoch,),
            )
            if cur.rowcount != 1:
                raise Rejected("state")
        return True
