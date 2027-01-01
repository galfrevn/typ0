"""Durable local resource reservations. Only the trusted host may configure or settle."""

import os
import sqlite3
import stat
from contextlib import closing, contextmanager
from dataclasses import astuple, dataclass
from pathlib import Path

from .policy import _identifier, _number


@dataclass(frozen=True)
class Resources:
    cost_microusd: int
    cpu_ms: int
    wall_ms: int
    memory_bytes: int
    disk_bytes: int
    processes: int
    workers: int

    def __post_init__(self):
        if not all(map(_number, astuple(self))):
            raise ValueError("invalid_resources")


@dataclass(frozen=True)
class Account:
    organization: str
    project: str
    actor: str
    provider: str
    run: str
    job: str = None

    def keys(self):
        ids = astuple(self)
        if self.job is None:
            ids = ids[:-1]
        if not all(map(_identifier, ids)):
            raise ValueError("invalid_account")
        # IDs come from the installation, never from the candidate.
        return tuple(zip(("organization", "project", "actor", "provider", "run", "job"), ids))


class Budget:
    def __init__(self, path):
        self.path = Path(path)
        if not self.path.is_absolute() or os.name != "posix":
            raise ValueError("expected_private_posix_path")

    def _directory(self):
        st = self.path.parent.lstat()
        if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & 0o077:
            raise PermissionError("unsafe_budget_directory")

    @contextmanager
    def _write(self):
        self._directory()
        st = self.path.lstat()
        if (not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid()
                or st.st_mode & 0o077 or st.st_nlink != 1):
            raise PermissionError("unsafe_budget")
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=rw", uri=True)) as db, db:
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("PRAGMA synchronous=FULL")
            db.execute("PRAGMA fullfsync=ON")
            db.execute("BEGIN IMMEDIATE")
            yield db

    def initialize(self):
        self._directory()
        os.close(os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        with self._write() as db:
            db.execute("""CREATE TABLE accounts (
                org TEXT, project TEXT, actor TEXT, provider TEXT,
                run TEXT PRIMARY KEY, job TEXT) WITHOUT ROWID""")
            db.execute("""CREATE TABLE breaches (
                id TEXT PRIMARY KEY, receipt TEXT, money INTEGER, cpu INTEGER,
                wall INTEGER, memory INTEGER, disk INTEGER,
                procs INTEGER, workers INTEGER) WITHOUT ROWID""")
            db.execute("""CREATE TABLE quotas (
                kind TEXT, id TEXT, money INTEGER, cpu INTEGER, wall INTEGER,
                memory INTEGER, disk INTEGER, procs INTEGER, workers INTEGER,
                PRIMARY KEY(kind,id)) WITHOUT ROWID""")
            db.execute("""CREATE TABLE balances (
                kind TEXT, id TEXT, money INTEGER, cpu INTEGER, wall INTEGER,
                memory INTEGER, disk INTEGER, procs INTEGER, workers INTEGER,
                PRIMARY KEY(kind,id)) WITHOUT ROWID""")
            db.execute("""CREATE TABLE holds (
                id TEXT PRIMARY KEY, org TEXT, project TEXT, actor TEXT, provider TEXT,
                run TEXT, job TEXT, money INTEGER, cpu INTEGER, wall INTEGER,
                memory INTEGER, disk INTEGER, procs INTEGER, workers INTEGER) WITHOUT ROWID""")
            db.execute("""CREATE TABLE receipts (
                id TEXT PRIMARY KEY, receipt TEXT NOT NULL UNIQUE, money INTEGER,
                cpu INTEGER, wall INTEGER, memory INTEGER, disk INTEGER,
                procs INTEGER, workers INTEGER) WITHOUT ROWID""")

    def configure(self, account, caps):
        """Register new scopes. Already configured scopes keep their existing balances."""
        keys = account.keys()
        if set(caps) != {k for k, _ in keys} or any(type(v) is not Resources for v in caps.values()):
            raise ValueError("missing_quota")
        with self._write() as db:
            db.execute("INSERT OR IGNORE INTO accounts VALUES (?,?,?,?,?,?)", astuple(account))
            self._check(db, account)
            for kind, name in keys:
                values = (kind, name, *astuple(caps[kind]))
                current = db.execute("SELECT * FROM quotas WHERE kind=? AND id=?", (kind, name)).fetchone()
                if current:
                    if current != values:
                        raise PermissionError("quota_conflict")
                    self._balance(db, (kind, name))
                else:
                    db.execute("INSERT INTO quotas VALUES (?,?,?,?,?,?,?,?,?)", values)
                    db.execute("INSERT INTO balances VALUES (?,?,?,?,?,?,?,?,?)", values)

    @staticmethod
    def _balance(db, key):
        row = db.execute("SELECT money,cpu,wall,memory,disk,procs,workers FROM balances "
                         "WHERE kind=? AND id=?", key).fetchone()
        if not row:
            raise PermissionError("missing_quota")
        return Resources(*row)

    @staticmethod
    def _check(db, account):
        if db.execute("SELECT * FROM accounts WHERE run=?", (account.run,)).fetchone() != astuple(account):
            raise PermissionError("unconfigured_account")
        if db.execute("SELECT 1 FROM breaches LIMIT 1").fetchone():
            raise PermissionError("suspended")

    def balances(self, account):
        with self._write() as db:
            self._check(db, account)
            return {key[0]: self._balance(db, key) for key in account.keys()}

    def _adjust(self, db, account, delta):
        for key in account.keys():
            old = astuple(self._balance(db, key))
            new = tuple(x + y for x, y in zip(old, delta))
            if not all(map(_number, new)):
                raise PermissionError("quota_exceeded")
            db.execute("""UPDATE balances SET money=?,cpu=?,wall=?,memory=?,disk=?,procs=?,workers=?
                          WHERE kind=? AND id=?""", (*new, *key))

    def reserve(self, request, account, maximum):
        """Return only after commit. A duplicate identity never gives another dispatch."""
        if not _identifier(request) or type(account) is not Account or type(maximum) is not Resources:
            raise ValueError("invalid_request")
        with self._write() as db:
            self._check(db, account)
            db.execute("INSERT INTO holds VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                       (request, *astuple(account), *astuple(maximum)))
            self._adjust(db, account, tuple(-v for v in astuple(maximum)))

    def _suspend_overrun(self, request, receipt, actual):
        if not _identifier(request) or type(actual) is not int or not 0 <= actual < 2**63:
            raise PermissionError("unconfirmed")
        receipt = receipt if _identifier(receipt) else None
        with self._write() as db:
            row = db.execute("SELECT * FROM holds WHERE id=?", (request,)).fetchone()
            if not row:
                raise PermissionError("unknown_reservation")
            money = row[7]
            if actual <= money:
                raise PermissionError("unconfirmed")
            db.execute("INSERT OR IGNORE INTO breaches VALUES (?,?,?,?,?,?,?,?,?)",
                       (request, receipt, actual, 0, 0, 0, 0, 0, 0))
        raise PermissionError("suspended")

    def settle(self, request, receipt, actual, *, retired):
        """Release capacity only with complete usage and confirmed teardown."""
        if (not _identifier(request) or not _identifier(receipt)
                or type(actual) is not Resources or retired is not True):
            raise PermissionError("unconfirmed")
        with self._write() as db:
            row = db.execute("SELECT * FROM holds WHERE id=?", (request,)).fetchone()
            if not row:
                raise PermissionError("unknown_reservation")
            breach = db.execute(
                "SELECT 1 FROM breaches WHERE id=?", (request,)
            ).fetchone()
            if breach:
                raise PermissionError("suspended")
            record = (request, receipt, *astuple(actual))
            old = db.execute("SELECT * FROM receipts WHERE id=?", (request,)).fetchone()
            if old == record:
                return False
            bound = astuple(Resources(*row[7:]))
            if any(x > y for x, y in zip(astuple(actual), bound)):
                db.execute("INSERT OR IGNORE INTO breaches VALUES (?,?,?,?,?,?,?,?,?)", record)
                db.commit()
                raise PermissionError("suspended")
            if old:
                raise PermissionError("usage_conflict")
            db.execute("INSERT INTO receipts VALUES (?,?,?,?,?,?,?,?,?)", record)
            refund = tuple(y - x for x, y in zip(astuple(actual), bound[:3]))
            self._adjust(db, Account(*row[1:7]), refund + bound[3:])
            return True

    def settled(self, request):
        if not _identifier(request):
            return False
        with self._write() as db:
            return db.execute(
                "SELECT 1 FROM holds "
                "JOIN receipts ON receipts.id=holds.id "
                "LEFT JOIN breaches ON breaches.id=holds.id "
                "WHERE holds.id=? AND breaches.id IS NULL",
                (request,),
            ).fetchone() is not None

    def outstanding(self, after=""):
        if after != "" and not _identifier(after):
            raise ValueError("invalid_cursor")
        with self._write() as db:
            return [r[0] for r in db.execute(
                "SELECT holds.id FROM holds LEFT JOIN receipts USING(id) "
                "WHERE receipt IS NULL AND id>? "
                "UNION SELECT id FROM breaches WHERE id>? "
                "ORDER BY id LIMIT 256",
                (after, after),
            )]
