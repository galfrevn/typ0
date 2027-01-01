"""Single-host durable runner authority for one trusted local host/account.

Stores monotonic RunnerRegistry terms in one locked root. It does not protect against filesystem rollback or host compromise. Re-entry requires literal True from the trusted verify_retired callback under mandatory external antirollback.
"""

import fcntl
import os
import sqlite3
import stat

from contextlib import closing
from contextlib import contextmanager
from threading import current_thread

from .runners import Rejected
from .runners import RunnerRegistry

_MAX = (1 << 63) - 1

_CREATE = (
    "CREATE TABLE authority("
    "singleton INTEGER PRIMARY KEY CHECK(singleton=1),"
    "epoch INTEGER NOT NULL CHECK(epoch>=0 AND epoch<=9223372036854775807),"
    "pending INTEGER NOT NULL CHECK(pending IN(0,1)))"
)

_DELEGATED = frozenset((
    "select",
    "confirm_receipt",
    "verify_dedicated_claim",
    "finalize",
    "finalize_dedicated",
    "revoke",
    "disconnect",
    "prove_teardown",
    "status",
    "status_for",
    "confirm_bytes",
))


def _root(root):
    if (
        type(root) is not str
        or not os.path.isabs(root)
        or os.path.normpath(root) != root
    ):
        raise Rejected("root")
    return root


@contextmanager
def _locked(root):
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
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as e:
            raise Rejected("lock") from e
        yield
    finally:
        os.close(fd)


def _path(root):
    path = os.path.join(root, "authority.db")
    try:
        fd = os.open(path, os.O_RDWR | os.O_NOFOLLOW | os.O_CLOEXEC)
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


def _schema(db):
    rows = db.execute("SELECT type,name,sql FROM sqlite_master").fetchall()
    if (
        len(rows) != 1
        or rows[0][0] != "table"
        or rows[0][1] != "authority"
        or rows[0][2] != _CREATE
    ):
        raise Rejected("schema")


def _state(db):
    rows = db.execute(
        "SELECT singleton,epoch,pending FROM authority"
    ).fetchall()
    if len(rows) != 1:
        raise Rejected("state")
    singleton, epoch, pending = rows[0]
    if (
        type(singleton) is not int
        or singleton != 1
        or type(epoch) is not int
        or epoch < 0
        or epoch > _MAX
        or type(pending) is not int
        or pending not in (0, 1)
    ):
        raise Rejected("state")
    if epoch == 0 and pending == 1:
        raise Rejected("state")
    return epoch, pending


def _run(root, op, verify=None):
    if op not in ("init", "enter", "reconcile", "recover"):
        raise Rejected("op")
    if op == "init":
        path = os.path.join(root, "authority.db")
        flags = (
            os.O_CREAT
            | os.O_EXCL
            | os.O_RDWR
            | os.O_NOFOLLOW
            | os.O_CLOEXEC
        )
        try:
            fd = os.open(path, flags, 0o600)
        except OSError as e:
            raise Rejected("db") from e
        os.close(fd)
        try:
            os.chmod(path, 0o600)
        except OSError as e:
            raise Rejected("db mode") from e
    path = _path(root)
    try:
        db = sqlite3.connect(path, timeout=0)
    except sqlite3.Error as e:
        raise Rejected("sqlite") from e
    with closing(db):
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
        try:
            db.execute("BEGIN IMMEDIATE")
            if op == "init":
                db.execute(_CREATE)
                db.execute(
                    "INSERT INTO authority(singleton,epoch,pending) "
                    "VALUES(1,0,0)"
                )
                result = None
            elif op == "enter":
                _schema(db)
                epoch, pending = _state(db)
                if pending != 0:
                    raise Rejected("recover required")
                if epoch >= _MAX:
                    raise Rejected("term")
                new_epoch = epoch + 1
                cur = db.execute(
                    "UPDATE authority SET epoch=?,pending=1 "
                    "WHERE singleton=1 AND epoch=? AND pending=0",
                    (new_epoch, epoch),
                )
                if cur.rowcount != 1:
                    raise Rejected("state")
                result = new_epoch
            elif op in ("recover", "reconcile"):
                if not callable(verify):
                    raise Rejected("callback")
                _schema(db)
                epoch, pending = _state(db)
                if pending != 1:
                    raise Rejected(
                        "clean" if op == "recover" else "pending"
                    )
                if epoch <= 0:
                    raise Rejected("term")
                pid = os.getpid()
                if verify(epoch) is not True:
                    raise Rejected(
                        "retired" if op == "recover" else "reconcile"
                    )
                if os.getpid() != pid:
                    raise Rejected("fork")
                if op == "recover":
                    cur = db.execute(
                        "UPDATE authority SET pending=0 "
                        "WHERE singleton=1 AND epoch=? AND pending=1",
                        (epoch,),
                    )
                    if cur.rowcount != 1:
                        raise Rejected("state")
                    result = epoch
                else:
                    result = True
            db.commit()
        except sqlite3.Error as e:
            try:
                db.rollback()
            except sqlite3.Error:
                pass
            raise Rejected("sqlite") from e
        except BaseException:
            try:
                db.rollback()
            except sqlite3.Error:
                pass
            raise
        return result


def initialize(root):
    """Create a new private root and authority database."""
    root = _root(root)
    try:
        os.mkdir(root, 0o700)
    except OSError as e:
        raise Rejected("new root") from e
    try:
        os.chmod(root, 0o700)
    except OSError as e:
        raise Rejected("root mode") from e
    with _locked(root):
        _run(root, "init")


def recover(root, verify_retired):
    """Retire a pending term using a trusted callback returning literal True."""
    root = _root(root)
    if not callable(verify_retired):
        raise Rejected("callback")
    with _locked(root):
        return _run(root, "recover", verify_retired)


def _reconcile(root, callback):
    """Run callback at the current pending term without clearing it."""
    root = _root(root)
    if not callable(callback):
        raise Rejected("callback")
    with _locked(root):
        return _run(root, "reconcile", callback)


class Authority:
    """Single-use, single-thread exclusive authority context."""

    def __init__(self, root, verify_receipt, verify_teardown, *, now=None):
        self._root = _root(root)
        if not callable(verify_receipt) or not callable(verify_teardown):
            raise Rejected("callback")
        if now is not None and not callable(now):
            raise Rejected("clock")
        self._vr = verify_receipt
        self._vt = verify_teardown
        self._now = now
        self._used = False
        self._active = False
        self._busy = False
        self._lock_cm = None
        self.__registry = None
        self._epoch = 0
        self._pid = None
        self._thread = None

    def _guard(self):
        if not self._active:
            raise Rejected("closed")
        if os.getpid() != self._pid:
            raise Rejected("fork")
        if current_thread() is not self._thread:
            raise Rejected("thread")
        if self._busy:
            raise Rejected("nested")

    def _invoke(self, name, *args, **kwargs):
        self._guard()
        if name not in _DELEGATED:
            raise Rejected("delegated")
        reg = self.__registry
        self._busy = True
        try:
            return getattr(reg, name)(*args, **kwargs)
        finally:
            self._busy = False

    def __getattr__(self, name):
        if name not in _DELEGATED:
            raise AttributeError(name)

        def call(*args, **kwargs):
            return self._invoke(name, *args, **kwargs)

        return call

    @property
    def epoch(self):
        """Current durable authority term."""
        self._guard()
        return self._epoch

    def register(self, principal, project, runner_id, epoch, capabilities,
                 version, limits):
        """Register a runner at the current authority term."""
        self._guard()
        if type(epoch) is not int or epoch != self._epoch:
            raise Rejected("epoch")
        reg = self.__registry
        self._busy = True
        try:
            return reg.register(
                principal,
                project,
                runner_id,
                epoch,
                capabilities,
                version,
                limits,
            )
        finally:
            self._busy = False

    def __enter__(self):
        if self._used:
            raise Rejected("single use")
        self._used = True
        cm = _locked(self._root)
        cm.__enter__()
        try:
            epoch = _run(self._root, "enter")
            reg = RunnerRegistry(self._vr, self._vt, now=self._now)
        except BaseException:
            cm.__exit__(None, None, None)
            raise
        self._lock_cm = cm
        self.__registry = reg
        self._epoch = epoch
        self._pid = os.getpid()
        self._thread = current_thread()
        self._active = True
        return self

    def __exit__(self, exc_type, exc, tb):
        self._guard()
        self._active = False
        self.__registry = None
        cm = self._lock_cm
        self._lock_cm = None
        if cm is not None:
            cm.__exit__(None, None, None)
        return False
