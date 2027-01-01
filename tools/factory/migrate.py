import contextlib
import os
import pathlib
import shutil
import sqlite3
import tempfile
import stat

from . import protocol, team

_MAX = protocol._MAX_INT
_P2 = [
    ("tenant", "TEXT", 1, 1),
    ("project", "TEXT", 1, 2),
    ("quota_microusd", "INTEGER", 1, 0),
]
_R2 = [
    ("digest", "TEXT", 0, 1),
    ("tenant", "TEXT", 1, 0),
    ("actor", "TEXT", 1, 0),
    ("role", "TEXT", 1, 0),
    ("projects", "TEXT", 1, 0),
    ("revoked", "INTEGER", 1, 0),
]
_J2 = [
    ("tenant", "TEXT", 1, 1),
    ("project", "TEXT", 1, 2),
    ("receipt_id", "TEXT", 1, 3),
    ("actor", "TEXT", 1, 0),
    ("reason", "TEXT", 1, 0),
    ("rejected_at", "INTEGER", 1, 0),
]
_P3 = _P2 + [("spent_microusd", "INTEGER", 1, 0)]
_QM = [
    ("tenant", "TEXT", 1, 0),
    ("project", "TEXT", 1, 0),
    ("quota_microusd", "INTEGER", 1, 0),
    ("next_cursor", "INTEGER", 1, 0),
]
_QJ = [
    ("job_id", "TEXT", 0, 1),
    ("job_revision", "INTEGER", 1, 0),
    ("state", "TEXT", 1, 0),
    ("cost_microusd", "INTEGER", 1, 0),
]


def _offline(confirm_offline):
    if not callable(confirm_offline) or confirm_offline() is not True:
        raise ValueError("offline proof required")


def _sidecars(path):
    text = str(path)
    for suffix in ("-wal", "-shm", "-journal"):
        if os.path.lexists(text + suffix):
            raise ValueError("sidecar present")


def _reject_symlinks(path):
    p = pathlib.Path(path)
    for comp in list(p.parents) + [p]:
        try:
            st = os.lstat(str(comp))
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(st.st_mode):
            raise ValueError("insecure symlink")


def _dir(path):
    _reject_symlinks(path)
    try:
        st = os.lstat(str(path))
    except FileNotFoundError:
        raise ValueError("missing directory") from None
    if not stat.S_ISDIR(st.st_mode):
        raise ValueError("insecure directory")
    team._require_private_dir(path)


def _file(path):
    _reject_symlinks(path.parent)
    try:
        st = os.lstat(str(path))
    except FileNotFoundError:
        raise ValueError("missing file") from None
    if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
        raise ValueError("insecure file")
    team._require_private_file(path)
    _sidecars(path)


def _info(db, table):
    return [(row[1], row[2].upper(), row[3], row[5])
            for row in db.execute("PRAGMA table_info(%s)" % table)]


def _tables(db):
    return {row[0] for row in db.execute(
        "SELECT name FROM sqlite_master WHERE type='table' "
        "AND name NOT LIKE 'sqlite_%'")}


def _auth_v2(db):
    ver = db.execute("PRAGMA user_version").fetchone()[0]
    if ver != 2:
        raise ValueError("unsupported authority schema")
    if _tables(db) != {"projects", "roles", "rejections"}:
        raise ValueError("inconsistent authority schema")
    if (_info(db, "projects") != _P2
            or _info(db, "roles") != _R2
            or _info(db, "rejections") != _J2):
        raise ValueError("inconsistent authority schema")
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='index' "
                  "AND name='roles_actor'").fetchone() is None:
        raise ValueError("inconsistent authority schema")
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='trigger'"
                  ).fetchone() is not None:
        raise ValueError("triggers rejected")


def _queue(path, tenant, project, quota):
    _file(path)
    db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True,
                         isolation_level=None)
    with contextlib.closing(db):
        db.execute("PRAGMA query_only=ON")
        if db.execute("PRAGMA user_version").fetchone()[0] != 1:
            raise ValueError("unsupported queue schema")
        if "meta" not in _tables(db) or "jobs" not in _tables(db):
            raise ValueError("inconsistent queue schema")
        if _info(db, "meta") != _QM or _info(db, "jobs")[:4] != _QJ:
            raise ValueError("inconsistent queue schema")
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='trigger'"
                      ).fetchone() is not None:
            raise ValueError("triggers rejected")
        rows = list(db.execute(
            "SELECT tenant, project, quota_microusd FROM meta"))
        if len(rows) != 1 or rows[0] != (tenant, project, quota):
            raise ValueError("mismatched project")
        total = 0
        for (cost,) in db.execute("SELECT cost_microusd FROM jobs"):
            if type(cost) is not int or cost < 0:
                raise ValueError("invalid queue sum")
            total += cost
        return total


def migrate_v2(root, *, confirm_offline, verified_spent):
    """Migrate a trusted offline host from v2 to v3.

    Both approvals must be supplied, the root must be in temporary exclusive
    use, old queues must reconcile to verified spend, and history is never
    zero-filled.
    """
    _offline(confirm_offline)
    if not callable(verified_spent):
        raise ValueError("missing accounting proof")
    if not (type(root) is str or isinstance(root, pathlib.Path)):
        raise ValueError("invalid root")
    base = pathlib.Path(root)
    if not base.is_absolute():
        raise ValueError("root must be absolute")
    _dir(base)
    authority = base / "authority.sqlite"
    _file(authority)

    st = os.stat(authority)
    pin = (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)
    # The private staging directory can remain after abrupt process death.
    with tempfile.TemporaryDirectory(dir=base, prefix=".migrate-") as td:
        staged = pathlib.Path(td) / "authority.sqlite"
        fd = os.open(staged, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as dst, authority.open("rb") as src:
            shutil.copyfileobj(src, dst)
        _upgrade(base, staged, confirm_offline, verified_spent)
        _file(authority)
        st = os.stat(authority)
        if (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns,
                st.st_ctime_ns) != pin:
            raise RuntimeError("authority changed during migration")
        _file(staged)
        fd = os.open(staged, os.O_RDWR | os.O_NOFOLLOW)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
        os.replace(staged, authority)
        _sync_dir(base)
        _sync_dir(td)
    _sync_dir(base)


def _sync_dir(path):
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _upgrade(base, authority, confirm_offline, verified_spent):
    db = sqlite3.connect(authority.as_uri() + "?mode=rw", uri=True,
                         isolation_level=None)
    with contextlib.closing(db):
        db.execute("PRAGMA synchronous=FULL")
        try:
            db.execute("BEGIN EXCLUSIVE")
            _auth_v2(db)
            rows = list(db.execute(
                "SELECT tenant, project, quota_microusd FROM projects"))
            proof = []
            for tenant, project, quota in rows:
                if not (type(tenant) is str and protocol._id(tenant)
                        and type(project) is str and protocol._id(project)
                        and type(quota) is int and 0 <= quota <= _MAX):
                    raise ValueError("invalid project")
                td = base / team._hex_id(tenant)
                pd = td / team._hex_id(project)
                _dir(td)
                _dir(pd)
                total = _queue(pd / "queue.sqlite", tenant, project, quota)
                spent = verified_spent(tenant, project)
                if type(spent) is not int or spent < 0 or spent > _MAX:
                    raise ValueError("invalid accounting proof")
                if spent != total:
                    raise ValueError("queue sum mismatch")
                if spent > quota:
                    raise ValueError("spent exceeds quota")
                proof.append((tenant, project, quota, spent))
            db.execute(
                "ALTER TABLE projects ADD COLUMN spent_microusd INTEGER "
                "NOT NULL DEFAULT 0 CHECK (spent_microusd>=0)")
            for tenant, project, quota, spent in proof:
                cur = db.execute(
                    "UPDATE projects SET spent_microusd = ? "
                    "WHERE tenant = ? AND project = ?",
                    (spent, tenant, project))
                if cur.rowcount != 1:
                    raise ValueError("update failed")
            db.execute("PRAGMA user_version = 3")
            if _tables(db) != {"projects", "roles", "rejections"}:
                raise ValueError("inconsistent migrated schema")
            if _info(db, "projects") != _P3:
                raise ValueError("inconsistent migrated schema")
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='trigger'"
                          ).fetchone() is not None:
                raise ValueError("triggers rejected")
            verified = set(db.execute(
                "SELECT tenant, project, quota_microusd, spent_microusd "
                "FROM projects"))
            if verified != set(proof):
                raise ValueError("row proof mismatch")
            _offline(confirm_offline)
            db.execute("COMMIT")
        except BaseException:
            try:
                db.execute("ROLLBACK")
            except Exception:
                pass
            raise
