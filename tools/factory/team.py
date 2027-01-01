"""Synchronous authenticated team API boundary and isolated command backends."""

import contextlib
import hashlib
import json
import os
import pathlib
import sqlite3
import stat
import time

from . import protocol
from .journal import Journal

__all__ = ["Denied", "TeamAPI", "TeamBackend"]

_MAX_PENDING = 128

_INBOX_SCHEMA = (
    "CREATE TABLE meta ("
    "tenant TEXT NOT NULL, project TEXT NOT NULL, state INTEGER NOT NULL, "
    "CHECK (state IN (0,1,2)))",
    "CREATE TABLE commands ("
    "receipt_id TEXT PRIMARY KEY, project TEXT NOT NULL, actor TEXT NOT NULL, "
    "idem_key TEXT NOT NULL, action TEXT NOT NULL, record TEXT NOT NULL, "
    "created_at INTEGER NOT NULL, acked_at INTEGER, "
    "UNIQUE (project, actor, idem_key))",
    "CREATE INDEX commands_pending ON commands (acked_at, created_at, receipt_id)",
)


class Denied(Exception):
    """Generic authorization or scope denial."""


def _require_private_dir(path):
    st = os.lstat(path)
    if (not stat.S_ISDIR(st.st_mode) or st.st_uid != os.geteuid()
            or (st.st_mode & 0o077) != 0):
        raise PermissionError("unsafe directory")


def _require_private_file(path):
    st = os.lstat(path)
    if (not stat.S_ISREG(st.st_mode) or st.st_uid != os.geteuid()
            or st.st_nlink != 1 or (st.st_mode & 0o077) != 0):
        raise PermissionError("unsafe file")


def _ensure_private_dir(path):
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        os.mkdir(path, 0o700)
        os.chmod(path, 0o700)
        st = os.lstat(path)
    if (not stat.S_ISDIR(st.st_mode) or st.st_uid != os.geteuid()
            or (st.st_mode & 0o077) != 0):
        raise PermissionError("unsafe directory")


def _path_exists(path):
    try:
        os.lstat(path)
        return True
    except FileNotFoundError:
        return False


def _hex_id(value):
    return value.encode("utf-8").hex()


class TeamBackend:
    """Durable command inbox and job journal for one tenant and project."""

    def __init__(self, root, tenant, project, *,
                 attest_retired=None, journal_purge=None):
        if not (type(tenant) is str and protocol._id(tenant)
                and type(project) is str and protocol._id(project)):
            raise ValueError("invalid tenant or project")
        if attest_retired is not None and not callable(attest_retired):
            raise ValueError("attest_retired must be callable")
        if journal_purge is not None and not callable(journal_purge):
            raise ValueError("journal_purge must be callable")
        if not (type(root) is str or isinstance(root, pathlib.Path)):
            raise ValueError("invalid root")
        root_path = pathlib.Path(root)
        if not root_path.is_absolute():
            raise ValueError("root must be absolute")
        _require_private_dir(root_path)
        tenant_dir = root_path / _hex_id(tenant)
        project_dir = tenant_dir / _hex_id(project)
        _ensure_private_dir(tenant_dir)
        project_existed = _path_exists(project_dir)
        _ensure_private_dir(project_dir)
        store_created = not project_existed
        self.tenant = tenant
        self.project = project
        self._dir = project_dir
        self._inbox_path = self._dir / "inbox.sqlite"
        self._journal_path = self._dir / "journal.sqlite"
        self._attest_retired = attest_retired
        self._journal_purge = journal_purge
        self._ensure_inbox(create=store_created)
        db, state = self._open()
        with contextlib.closing(db):
            pass
        if state == 0:
            self._ensure_journal(create=store_created)

    def _ensure_inbox(self, create):
        created = False
        try:
            os.lstat(self._inbox_path)
        except FileNotFoundError:
            if not create:
                raise FileNotFoundError("inbox missing")
            try:
                fd = os.open(self._inbox_path,
                             os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
                os.close(fd)
                created = True
            except FileExistsError:
                created = False
        _require_private_file(self._inbox_path)
        uri = self._inbox_path.as_uri() + "?mode=rw"
        db = sqlite3.connect(uri, uri=True, isolation_level=None)
        try:
            db.execute("PRAGMA journal_mode=DELETE")
            db.execute("PRAGMA synchronous=FULL")
            if created:
                db.execute("BEGIN IMMEDIATE")
                try:
                    for stmt in _INBOX_SCHEMA:
                        db.execute(stmt)
                    db.execute(
                        "INSERT INTO meta (tenant, project, state) VALUES (?,?,0)",
                        (self.tenant, self.project),
                    )
                    db.execute("PRAGMA user_version=1")
                    db.execute("COMMIT")
                except BaseException:
                    with contextlib.suppress(sqlite3.Error):
                        db.execute("ROLLBACK")
                    raise
            else:
                version = db.execute("PRAGMA user_version").fetchone()[0]
                if version != 1:
                    raise ValueError("unsupported inbox schema")
                row = db.execute(
                    "SELECT tenant, project, state FROM meta"
                ).fetchone()
                if row is None or row[0] != self.tenant or row[1] != self.project:
                    raise ValueError("inbox mismatch")
        except BaseException:
            db.close()
            raise
        else:
            db.close()

    def _ensure_journal(self, create):
        journal = Journal(self._journal_path, self.project)
        try:
            os.lstat(self._journal_path)
        except FileNotFoundError:
            if not create:
                raise FileNotFoundError("journal missing")
            try:
                journal.initialize()
            except FileExistsError:
                pass
        journal.replay("job", "probe")

    def _open(self):
        _require_private_dir(self._dir)
        _require_private_file(self._inbox_path)
        uri = self._inbox_path.as_uri() + "?mode=rw"
        db = sqlite3.connect(uri, uri=True, isolation_level=None)
        try:
            db.execute("PRAGMA synchronous=FULL")
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version != 1:
                raise ValueError("unsupported inbox schema")
            row = db.execute(
                "SELECT tenant, project, state FROM meta"
            ).fetchone()
            if row is None or row[0] != self.tenant or row[1] != self.project:
                raise ValueError("inbox mismatch")
            return db, row[2]
        except BaseException:
            db.close()
            raise

    @contextlib.contextmanager
    def _tx(self, allowed_states):
        db, _ = self._open()
        with contextlib.closing(db):
            db.execute("BEGIN IMMEDIATE")
            try:
                row = db.execute(
                    "SELECT state FROM meta WHERE tenant=? AND project=?",
                    (self.tenant, self.project),
                ).fetchone()
                if row is None or row[0] not in allowed_states:
                    raise Denied("denied")
                yield db
            except BaseException:
                with contextlib.suppress(sqlite3.Error):
                    db.execute("ROLLBACK")
                raise
            else:
                db.execute("COMMIT")

    def get_job(self, job_id):
        if not (type(job_id) is str and protocol._id(job_id)):
            raise protocol.ProtocolError("invalid")
        with self._tx((0,)):
            snap = self._journal().snapshot("job", job_id)
            if snap is None:
                return None
            event = snap["event"]
            records = snap["records"]
            attempt_id = event.get("attempt_id")
            candidate = records.get("candidate")
            if isinstance(candidate, dict) and candidate.get("attempt_id") not in (None, attempt_id):
                records.pop("candidate", None)
            if attempt_id is None:
                records.pop("attempt", None)
            return snap

    def follow_job(self, job_id, after):
        if not (type(job_id) is str and protocol._id(job_id)):
            raise protocol.ProtocolError("invalid")
        if type(after) is not int or after < 0 or after > protocol._MAX_INT:
            raise protocol.ProtocolError("invalid")
        with self._tx((0,)):
            journal = self._journal()
            if after == 0:
                page = journal.replay("job", job_id, after=0)
                if not page:
                    return {"events": [], "cursor": 0}
                if type(page[0]) is not dict or page[0].get("seq") != 1:
                    raise protocol.ProtocolError("gap")
                cursor = protocol.Cursor(self.project, "job", job_id)
                start = 0
                expected = 1
            else:
                page = journal.replay("job", job_id, after=after - 1)
                if not page or type(page[0]) is not dict:
                    raise protocol.ProtocolError("gap")
                if page[0].get("seq") != after:
                    raise protocol.ProtocolError("gap")
                cursor = protocol.Cursor(self.project, "job", job_id, last=page[0])
                start = 1
                expected = after + 1
            events = []
            for event in page[start:]:
                if type(event) is not dict:
                    raise protocol.ProtocolError("invalid")
                seq = event.get("seq")
                if type(seq) is not int or seq < 1 or seq > protocol._MAX_INT:
                    raise protocol.ProtocolError("invalid")
                if seq != expected:
                    raise protocol.ProtocolError("gap")
                line = (json.dumps(event, sort_keys=True, separators=(",", ":"),
                                   ensure_ascii=False) + "\n").encode("utf-8")
                accepted = cursor.accept(line)
                if accepted is not None:
                    events.append(accepted)
                expected += 1
            if events:
                cursor_value = events[-1]["seq"]
            else:
                cursor_value = after
            return {"events": events, "cursor": cursor_value}

    def _journal(self):
        return Journal(self._journal_path, self.project)

    def _current_job_event(self, job_id):
        snap = self._journal().snapshot("job", job_id)
        if snap is None:
            return None
        ev = snap.get("event") if type(snap) is dict else None
        if type(ev) is not dict:
            raise protocol.ProtocolError("invalid")
        rev = ev.get("job_revision")
        if type(rev) is not int or rev <= 0:
            raise protocol.ProtocolError("invalid")
        return ev

    def submit(self, actor, record, *, check_answer=False):
        if not (type(actor) is str and protocol._id(actor)):
            raise protocol.ProtocolError("invalid")
        rec = protocol.validate(record, "control")
        action = rec["action"]
        if action in ("get", "follow"):
            raise protocol.ProtocolError("unsupported")
        if rec["project_id"] != self.project or rec["actor"] != actor:
            raise protocol.ProtocolError("scope")
        key = rec["idempotency_key"]
        if not (type(key) is str and protocol._id(key)):
            raise protocol.ProtocolError("invalid")
        payload = json.dumps(rec, sort_keys=True, separators=(",", ":"))
        receipt = "rcpt_" + hashlib.sha256(
            "\x00".join((self.tenant, self.project, actor, key, payload)).encode("utf-8")
        ).hexdigest()[:40]
        now = int(time.time())
        with self._tx((0,)) as db:
            row = db.execute(
                "SELECT receipt_id, record FROM commands "
                "WHERE project=? AND actor=? AND idem_key=?",
                (self.project, actor, key),
            ).fetchone()
            if row is not None:
                if row[1] == payload:
                    return row[0]
                raise protocol.ProtocolError("conflict")
            object_id = rec["object_id"]
            expected = rec["expected_revision"]
            event = self._current_job_event(object_id)
            if action == "create":
                if event is not None:
                    raise protocol.ProtocolError("conflict")
            elif check_answer and action == "answer":
                if type(event) is not dict:
                    raise protocol.ProtocolError("stale")
                if (event.get("type") != "decision.required"
                        or event.get("state") != "waiting_input"
                        or event.get("attempt_id") != rec["question_id"]
                        or type(event.get("job_revision")) is not int
                        or event.get("job_revision") != expected):
                    raise protocol.ProtocolError("stale")
                if event.get("actor") != actor:
                    raise Denied("denied")
            else:
                current = event.get("job_revision") if type(event) is dict else None
                if current is None or current != expected:
                    raise protocol.ProtocolError("stale")
                if action in ("pause", "resume", "cancel"):
                    state = event.get("state")
                    kind = event.get("type")
                    if state in ("cancelled", "delivered", "failed",
                                 "superseded"):
                        raise protocol.ProtocolError("conflict")
                    if action == "pause":
                        if (kind in ("decision.required", "decision.recorded")
                                or state == "paused"):
                            raise protocol.ProtocolError("conflict")
                    elif action == "resume":
                        if (kind in ("decision.required", "decision.recorded")
                                or state != "paused"):
                            raise protocol.ProtocolError("conflict")
            checked_answer = check_answer and action == "answer"
            if checked_answer or action in ("pause", "resume", "cancel"):
                for stored_action, stored in db.execute(
                        "SELECT action, record FROM commands "
                        "WHERE project=? AND acked_at IS NULL "
                        "AND action IN ('answer','cancel','pause','resume')",
                        (self.project,)):
                    try:
                        other = json.loads(stored)
                    except (TypeError, ValueError):
                        raise protocol.ProtocolError("invalid")
                    if (type(other) is not dict
                            or other.get("action") != stored_action
                            or stored_action not in ("answer", "cancel",
                                                     "pause", "resume")):
                        raise protocol.ProtocolError("invalid")
                    if other.get("object_id") == object_id:
                        raise protocol.ProtocolError("conflict")
            try:
                db.execute(
                    "INSERT INTO commands "
                    "(receipt_id, project, actor, idem_key, action, record, created_at) "
                    "VALUES (?,?,?,?,?,?,?)",
                    (receipt, self.project, actor, key, action, payload, now),
                )
            except sqlite3.IntegrityError:
                row = db.execute(
                    "SELECT receipt_id, record FROM commands "
                    "WHERE project=? AND actor=? AND idem_key=?",
                    (self.project, actor, key),
                ).fetchone()
                if row is not None and row[1] == payload:
                    return row[0]
                raise protocol.ProtocolError("conflict")
            return receipt

    def pending(self, limit=64):
        if type(limit) is not int or limit < 1 or limit > _MAX_PENDING:
            raise protocol.ProtocolError("limit")
        with self._tx((0,)) as db:
            rows = db.execute(
                "SELECT receipt_id, record FROM commands "
                "WHERE project=? AND acked_at IS NULL "
                "ORDER BY created_at ASC, receipt_id ASC LIMIT ?",
                (self.project, limit),
            ).fetchall()
        return [{"receipt_id": r[0], "record": json.loads(r[1])} for r in rows]

    def acknowledge(self, receipt_id):
        if not (type(receipt_id) is str and protocol._id(receipt_id)):
            raise protocol.ProtocolError("invalid")
        now = int(time.time())
        with self._tx((0,)) as db:
            row = db.execute(
                "SELECT acked_at FROM commands WHERE receipt_id=? AND project=?",
                (receipt_id, self.project),
            ).fetchone()
            if row is None:
                raise protocol.ProtocolError("invalid")
            if row[0] is not None:
                return False
            db.execute(
                "UPDATE commands SET acked_at=? "
                "WHERE receipt_id=? AND project=? AND acked_at IS NULL",
                (now, receipt_id, self.project),
            )
            return True

    def revoke(self):
        with self._tx((0, 1)) as db:
            row = db.execute(
                "SELECT state FROM meta WHERE tenant=? AND project=?",
                (self.tenant, self.project),
            ).fetchone()
            if row is None:
                raise Denied("denied")
            if row[0] == 1:
                return True
            if row[0] != 0:
                raise Denied("denied")
            db.execute(
                "UPDATE meta SET state=1 WHERE tenant=? AND project=?",
                (self.tenant, self.project),
            )
            return True

    def purge(self, authorize=None):
        if authorize is not None and not callable(authorize):
            raise protocol.ProtocolError("unsupported")
        db, state = self._open()
        with contextlib.closing(db):
            pass
        if state == 2:
            return True
        if not callable(self._attest_retired) or not callable(self._journal_purge):
            raise protocol.ProtocolError("unsupported")
        if state == 0:
            self.revoke()
        db, state = self._open()
        with contextlib.closing(db):
            pass
        if state == 2:
            return True
        if state != 1:
            raise protocol.ProtocolError("conflict")
        journal = self._journal()
        if journal.pending():
            raise protocol.ProtocolError("conflict")
        try:
            retired = self._attest_retired(self.tenant, self.project)
        except Exception:
            raise Denied("denied") from None
        if type(retired) is not bool or retired is not True:
            raise protocol.ProtocolError("conflict")
        if authorize is not None:
            try:
                allowed = authorize()
            except Exception:
                raise Denied("denied") from None
            if allowed is not True:
                raise Denied("denied")
        with self._tx((1,)) as db:
            row = db.execute(
                "SELECT state FROM meta WHERE tenant=? AND project=?",
                (self.tenant, self.project),
            ).fetchone()
            if row is None or row[0] != 1:
                raise protocol.ProtocolError("conflict")
            db.execute("DELETE FROM commands WHERE project=?", (self.project,))
        try:
            purged = self._journal_purge(
                self.tenant, self.project, self._journal_path
            )
        except Exception:
            raise Denied("denied") from None
        if type(purged) is not bool or purged is not True:
            raise protocol.ProtocolError("indeterminate")
        with self._tx((1,)) as db:
            row = db.execute(
                "SELECT state FROM meta WHERE tenant=? AND project=?",
                (self.tenant, self.project),
            ).fetchone()
            if row is None or row[0] != 1:
                raise protocol.ProtocolError("conflict")
            db.execute(
                "UPDATE meta SET state=2 WHERE tenant=? AND project=?",
                (self.tenant, self.project),
            )
        return True

_READ_ACTIONS = frozenset({"get", "follow"})
_OPERATE_ACTIONS = frozenset({"create", "pause", "answer", "resume", "cancel", "retry"})
_REVIEW_ACTIONS = frozenset({"approve_publication", "revoke"})
_MUTATING_ACTIONS = _OPERATE_ACTIONS | _REVIEW_ACTIONS
_ROLE_ACTIONS = {
    "reader": _READ_ACTIONS,
    "operator": _READ_ACTIONS | _OPERATE_ACTIONS,
    "reviewer": _READ_ACTIONS | _REVIEW_ACTIONS,
    "admin": _READ_ACTIONS | _OPERATE_ACTIONS | _REVIEW_ACTIONS,
    "coordinator": frozenset(),
}


class TeamAPI:
    """Synchronous authenticated boundary over trusted host resolvers."""

    def __init__(self, authenticate, resolve):
        if not callable(authenticate) or not callable(resolve):
            raise ValueError("callbacks required")
        self._authenticate = authenticate
        self._resolve = resolve

    def _authenticate_request(self, credential, tenant, project):
        if not (type(tenant) is str and protocol._id(tenant)
                and type(project) is str and protocol._id(project)):
            raise Denied("denied")
        try:
            result = self._authenticate(credential)
        except Exception:
            raise Denied("denied") from None
        if type(result) is not tuple or len(result) != 4:
            raise Denied("denied")
        auth_tenant, actor, role, allowed = result
        if not (type(auth_tenant) is str and protocol._id(auth_tenant)
                and type(actor) is str and protocol._id(actor)
                and role in _ROLE_ACTIONS
                and isinstance(allowed, frozenset)
                and all(type(x) is str and protocol._id(x) for x in allowed)):
            raise Denied("denied")
        if auth_tenant != tenant or project not in allowed:
            raise Denied("denied")
        return actor, role

    def _require_admin(self, credential, tenant, project, expected_actor=None):
        actor, role = self._authenticate_request(credential, tenant, project)
        if role != "admin":
            raise Denied("denied")
        if expected_actor is not None and actor != expected_actor:
            raise Denied("denied")
        return True

    def _check_actor_role(self, credential, tenant, project,
                          expected_actor, expected_role):
        actor, role = self._authenticate_request(credential, tenant, project)
        if (actor, role) != (expected_actor, expected_role):
            raise Denied("denied")

    def _resolve_backend(self, credential, tenant, project,
                         expected_actor, expected_role):
        try:
            backend = self._resolve(tenant, project)
        except Exception:
            raise Denied("denied") from None
        if (type(backend) is not TeamBackend
                or backend.tenant != tenant
                or backend.project != project):
            raise Denied("denied")
        self._check_actor_role(credential, tenant, project,
                               expected_actor, expected_role)
        return backend

    def request(self, credential, tenant, project, line, *,
                check_answer=False):
        actor, role = self._authenticate_request(credential, tenant, project)
        record = protocol.decode(line, "control")
        if record["project_id"] != project or record["actor"] != actor:
            raise Denied("denied")
        action = record["action"]
        if action not in _ROLE_ACTIONS[role]:
            raise Denied("denied")
        backend = self._resolve_backend(
            credential, tenant, project, actor, role
        )
        if action == "get":
            data = backend.get_job(record["object_id"])
            self._check_actor_role(credential, tenant, project, actor, role)
            return data
        if action == "follow":
            data = backend.follow_job(record["object_id"], record["cursor"])
            self._check_actor_role(credential, tenant, project, actor, role)
            return data
        if action in _MUTATING_ACTIONS:
            return backend.submit(
                actor, record, check_answer=check_answer
            )
        raise Denied("denied")

    def pending(self, credential, tenant, project, limit=64):
        actor, role = self._authenticate_request(credential, tenant, project)
        if role != "coordinator":
            raise Denied("denied")
        if type(limit) is not int or limit < 1 or limit > _MAX_PENDING:
            raise protocol.ProtocolError("limit")
        backend = self._resolve_backend(
            credential, tenant, project, actor, role
        )
        data = backend.pending(limit)
        self._check_actor_role(credential, tenant, project, actor, role)
        return data

    def acknowledge(self, credential, tenant, project, receipt_id):
        actor, role = self._authenticate_request(credential, tenant, project)
        if role != "coordinator":
            raise Denied("denied")
        if not (type(receipt_id) is str and protocol._id(receipt_id)):
            raise protocol.ProtocolError("invalid")
        backend = self._resolve_backend(
            credential, tenant, project, actor, role
        )
        return backend.acknowledge(receipt_id)

    def admin_revoke(self, credential, tenant, project):
        actor, role = self._authenticate_request(credential, tenant, project)
        if role != "admin":
            raise Denied("denied")
        backend = self._resolve_backend(
            credential, tenant, project, actor, role
        )
        return backend.revoke()

    def admin_purge(self, credential, tenant, project):
        actor, role = self._authenticate_request(credential, tenant, project)
        if role != "admin":
            raise Denied("denied")
        backend = self._resolve_backend(
            credential, tenant, project, actor, role
        )
        return backend.purge(
            lambda: self._require_admin(credential, tenant, project, actor)
        )

    def admin_delete(self, credential, tenant, project):
        return self.admin_purge(credential, tenant, project)
