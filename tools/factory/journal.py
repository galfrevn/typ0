import contextlib
import json
import os
import pathlib
import sqlite3

from . import protocol

VERSION = 1
SCHEMA = (
    "CREATE TABLE meta (project TEXT NOT NULL)",
    "CREATE TABLE events ("
    "kind TEXT NOT NULL, sid TEXT NOT NULL, seq INTEGER NOT NULL, "
    "eid TEXT NOT NULL, request TEXT NOT NULL, projection TEXT NOT NULL, "
    "PRIMARY KEY (kind, sid, seq), UNIQUE (kind, sid, eid))",
    "CREATE TABLE intents ("
    "id TEXT PRIMARY KEY, ref TEXT NOT NULL, receipt TEXT UNIQUE)",
)
INDEX_V2 = "CREATE INDEX events_by_eid ON events (eid)"
GATED = frozenset({"job.accepted", "attempt.leased"})
LIMIT = 128


class Journal:
    def __init__(self, path, project_id):
        self.path = pathlib.Path(path)
        self.project_id = project_id if protocol._id(project_id) else None

    def _check(self):
        if not self.project_id:
            raise ValueError("invalid project id")
        if not self.path.is_absolute():
            raise ValueError("path must be absolute")
        parent = self.path.parent
        if parent.is_symlink() or not parent.is_dir() or parent.stat().st_uid != os.geteuid():
            raise PermissionError("unsafe directory")
        if (parent.stat().st_mode & 0o077) != 0:
            raise PermissionError("directory not private")
        try:
            st = os.lstat(self.path)
        except FileNotFoundError:
            raise FileNotFoundError("database missing")
        if not stat_is_regular(st) or st.st_uid != os.geteuid() or st.st_nlink != 1:
            raise PermissionError("unsafe database file")
        if (st.st_mode & 0o077) != 0:
            raise PermissionError("database not private")
        return st

    def initialize(self):
        if not self.project_id:
            raise ValueError("invalid project id")
        if not self.path.is_absolute():
            raise ValueError("path must be absolute")
        parent = self.path.parent
        if parent.is_symlink() or not parent.is_dir() or parent.stat().st_uid != os.geteuid():
            raise PermissionError("unsafe directory")
        if (parent.stat().st_mode & 0o077) != 0:
            raise PermissionError("directory not private")
        fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(fd)
        uri = self.path.as_uri() + "?mode=rw"
        db = sqlite3.connect(uri, uri=True, isolation_level=None)
        try:
            db.execute("PRAGMA journal_mode=DELETE")
            db.execute("PRAGMA synchronous=FULL")
            db.execute("BEGIN IMMEDIATE")
            for stmt in SCHEMA:
                db.execute(stmt)
            # Leading kind lets the planner choose this sparse lease index.
            db.execute(
                "CREATE INDEX events_by_lease ON events(kind, sid, seq) "
                "WHERE kind='job' AND instr(request, 'attempt.leased') > 0"
            )
            db.execute("INSERT INTO meta (project) VALUES (?)", (self.project_id,))
            db.execute("PRAGMA user_version=%d" % VERSION)
            db.execute("COMMIT")
        except BaseException:
            with contextlib.suppress(sqlite3.Error):
                db.execute("ROLLBACK")
            raise
        finally:
            db.close()

    def _open(self):
        self._check()
        uri = self.path.as_uri() + "?mode=rw"
        db = sqlite3.connect(uri, uri=True, isolation_level=None)
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version not in (1, 2):
            db.close()
            raise ValueError("unsupported schema version")
        project = db.execute("SELECT project FROM meta").fetchone()
        if project is None or project[0] != self.project_id:
            db.close()
            raise ValueError("project mismatch")
        return db, version

    @contextlib.contextmanager
    def _tx(self):
        db, version = self._open()
        with contextlib.closing(db):
            db.execute("PRAGMA synchronous=FULL")
            db.execute("BEGIN IMMEDIATE")
            try:
                yield db
            except BaseException:
                with contextlib.suppress(sqlite3.Error):
                    db.execute("ROLLBACK")
                raise
            else:
                db.execute("COMMIT")

    def migrate(self):
        db, version = self._open()
        with contextlib.closing(db):
            if version == 2:
                return
            db.execute("PRAGMA journal_mode=DELETE")
            db.execute("PRAGMA synchronous=FULL")
            db.execute("BEGIN IMMEDIATE")
            try:
                backup = self.path.with_name(self.path.name + ".bak")
                fd = os.open(backup, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
                os.close(fd)
                src = sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)
                with contextlib.closing(src):
                    dst = sqlite3.connect(str(backup))
                    with contextlib.closing(dst):
                        src.backup(dst)
                db.execute(INDEX_V2)
                db.execute("PRAGMA user_version=2")
                db.execute("COMMIT")
            except BaseException:
                with contextlib.suppress(sqlite3.Error):
                    db.execute("ROLLBACK")
                raise

    def append(self, event, *, expected, records=None, intent=None):
        ev = protocol.validate(event)
        if ev["project_id"] != self.project_id:
            raise ValueError("project mismatch")
        kind = ev["stream_kind"]
        sid = ev["stream_id"]
        if not isinstance(expected, int) or isinstance(expected, bool) or expected < 0:
            raise ValueError("invalid expected")
        if ev["seq"] != expected + 1:
            raise ValueError("seq mismatch")
        if records is None:
            records = {}
        if not isinstance(records, dict):
            raise ValueError("records must be a mapping")
        supplied = {}
        for rk, rec in records.items():
            vr = protocol.validate(rec, rk)
            if vr.get("project_id") != self.project_id:
                raise ValueError("record project mismatch")
            if "job_id" in vr and vr["job_id"] != ev.get("job_id"):
                raise ValueError("job_id mismatch")
            if "job_revision" in vr and vr["job_revision"] != ev.get("job_revision"):
                raise ValueError("job_revision mismatch")
            supplied[rk] = vr
        if intent is not None:
            if not (isinstance(intent, tuple) and len(intent) == 2
                    and all(protocol._id(x) for x in intent)):
                raise ValueError("invalid intent")
        request = json.dumps({
            "event": ev,
            "records": supplied,
            "intent": intent,
            "expected": expected,
        }, sort_keys=True)
        event_line = (json.dumps(ev, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")
        with self._tx() as db:
            prior = db.execute(
                "SELECT eid, request FROM events WHERE kind=? AND sid=? AND seq=?",
                (kind, sid, ev["seq"]),
            ).fetchone()
            if prior is not None:
                if prior[1] == request:
                    return False
                raise ValueError("sequence conflict")
            prev = db.execute(
                "SELECT eid, projection FROM events WHERE kind=? AND sid=? AND seq=?",
                (kind, sid, expected),
            ).fetchone()
            if expected > 0 and prev is None:
                raise ValueError("missing prior event")
            prior_event = None
            prior_records = {}
            if prev is not None:
                prior_proj = json.loads(prev[1])
                prior_event = prior_proj["event"]
                prior_records = prior_proj.get("records", {})
            cursor = protocol.Cursor(self.project_id, kind, sid, last=prior_event)
            cursor.accept(event_line)
            if intent is not None or ev["type"] in GATED:
                unresolved = db.execute(
                    "SELECT 1 FROM intents WHERE receipt IS NULL LIMIT 1"
                ).fetchone()
                if unresolved is not None:
                    raise ValueError("unresolved intents block event")
            merge_prior = (prior_event is not None
                           and ev.get("job_revision") == prior_event.get("job_revision"))
            projection_records = dict(prior_records) if merge_prior else {}
            projection_records.update(supplied)
            projection = json.dumps({"event": ev, "records": projection_records}, sort_keys=True)
            db.execute(
                "INSERT INTO events (kind, sid, seq, eid, request, projection) VALUES (?,?,?,?,?,?)",
                (kind, sid, ev["seq"], ev["event_id"], request, projection),
            )
            if intent is not None:
                db.execute(
                    "INSERT INTO intents (id, ref) VALUES (?,?)", intent
                )
            return True

    def snapshot(self, kind, sid):
        with self._tx() as db:
            row = db.execute(
                "SELECT projection FROM events WHERE kind=? AND sid=? ORDER BY seq DESC LIMIT 1",
                (kind, sid),
            ).fetchone()
        return json.loads(row[0]) if row else None

    def replay(self, kind, sid, *, after=0):
        with self._tx() as db:
            rows = db.execute(
                "SELECT projection FROM events WHERE kind=? AND sid=? AND seq>? ORDER BY seq ASC LIMIT ?",
                (kind, sid, after, LIMIT),
            ).fetchall()
        return [json.loads(r[0])["event"] for r in rows]

    def pending(self):
        with self._tx() as db:
            rows = db.execute(
                "SELECT id, ref FROM intents WHERE receipt IS NULL LIMIT ?", (LIMIT,)
            ).fetchall()
        return [(r[0], r[1]) for r in rows]

    def reconcile(self, intent_id, receipt_id):
        if not (protocol._id(intent_id) and protocol._id(receipt_id)):
            raise ValueError("invalid identifier")
        with self._tx() as db:
            row = db.execute(
                "SELECT receipt FROM intents WHERE id=?", (intent_id,)
            ).fetchone()
            if row is None:
                raise ValueError("unknown intent")
            if row[0] is not None:
                if row[0] == receipt_id:
                    return False
                raise ValueError("intent already reconciled")
            dup = db.execute(
                "SELECT 1 FROM intents WHERE receipt=? AND id<>?",
                (receipt_id, intent_id),
            ).fetchone()
            if dup is not None:
                raise ValueError("duplicate receipt")
            db.execute(
                "UPDATE intents SET receipt=? WHERE id=?", (receipt_id, intent_id)
            )
            return True


    def purge_retired(self, tenant, project, path):
        if not (type(tenant) is str and protocol._id(tenant)
                and type(project) is str and protocol._id(project)):
            raise ValueError("invalid tenant or project")
        if project != self.project_id:
            raise ValueError("project mismatch")
        if not isinstance(path, pathlib.Path) or path != self.path:
            raise ValueError("path mismatch")
        if not self.path.is_absolute():
            raise ValueError("path must be absolute")
        tenant_hex = tenant.encode("utf-8").hex()
        project_hex = project.encode("utf-8").hex()
        project_dir = self.path.parent
        tenant_dir = project_dir.parent
        root_dir = tenant_dir.parent
        if project_dir.name != project_hex or tenant_dir.name != tenant_hex:
            raise PermissionError("unsafe path")
        import stat
        for directory in (root_dir, tenant_dir, project_dir):
            st = os.lstat(directory)
            if (not stat.S_ISDIR(st.st_mode) or st.st_uid != os.geteuid()
                    or (st.st_mode & 0o077) != 0):
                raise PermissionError("unsafe directory")
        with self._tx() as db:
            unresolved = db.execute(
                "SELECT 1 FROM intents WHERE receipt IS NULL LIMIT 1"
            ).fetchone()
            if unresolved is not None:
                raise ValueError("unresolved intents")
            db.execute("DELETE FROM events")
            db.execute("DELETE FROM intents")
        return True


def stat_is_regular(st):
    import stat
    return stat.S_ISREG(st.st_mode)
