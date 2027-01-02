"""Durable local project authority for factory R05.

A service root is scoped to one region. Never share a root across regions.
Retire markers are global to the private service root and tenant/project.

Limits: applies only admitted create, pause, resume and cancel commands.
Unsupported actions fail closed. Queue index stores the latest entry per job
with an append-only cursor. Cost changes are recorded in the queue index and
are not journal events because the protocol has no cost event. Snapshot
verification requires a sha256 reference and a supplied snapshot API. Evidence
verification requires a host callback. Purge requires host attestation. No
sockets, shells, executables or memory subsystem are used.
"""

import contextlib
import errno
import fcntl
import hashlib
import json
import os
import pathlib
import sqlite3
import stat
import time

from . import protocol, team
from .journal import Journal
from .team import Denied, TeamAPI, TeamBackend

__all__ = ["Denied", "ReferenceVerifier", "Service"]

_AUTH_VERSION = 3
_QUEUE_VERSION = 1
_MAX_TOKEN_BYTES = 4096
_MAX_REJECT_REASON = 1024
_MAX_QUEUE_LIMIT = 128
_MAX_PROJECT_QUOTA = protocol._MAX_INT
_SUPPORTED_ACTIONS = frozenset(("create", "pause", "resume", "cancel"))
_WEB_ROLES = frozenset(("reader", "operator", "reviewer", "admin"))
_COST_ROLES = frozenset(("admin", "coordinator"))
_QUEUE_STATES = frozenset((
    "queued", "running", "preflight", "verifying", "waiting_input", "paused",
    "reviewable", "failed", "indeterminate", "delivered", "cancelled",
    "superseded",
))
_HEX = frozenset("0123456789abcdefABCDEF")

_AUTH_SCHEMA = (
    "CREATE TABLE projects ("
    "tenant TEXT NOT NULL, project TEXT NOT NULL, quota_microusd INTEGER NOT NULL, "
    "spent_microusd INTEGER NOT NULL CHECK (spent_microusd >= 0), "
    "PRIMARY KEY (tenant, project))",
    "CREATE TABLE roles ("
    "digest TEXT PRIMARY KEY, tenant TEXT NOT NULL, actor TEXT NOT NULL, "
    "role TEXT NOT NULL, projects TEXT NOT NULL, revoked INTEGER NOT NULL "
    "CHECK (revoked IN (0,1)))",
    "CREATE INDEX roles_actor ON roles (tenant, actor, revoked)",
    "CREATE TABLE rejections ("
    "tenant TEXT NOT NULL, project TEXT NOT NULL, receipt_id TEXT NOT NULL, "
    "actor TEXT NOT NULL, reason TEXT NOT NULL, rejected_at INTEGER NOT NULL, "
    "PRIMARY KEY (tenant, project, receipt_id))",
)

_QUEUE_SCHEMA = (
    "CREATE TABLE meta ("
    "tenant TEXT NOT NULL, project TEXT NOT NULL, quota_microusd INTEGER NOT NULL, "
    "next_cursor INTEGER NOT NULL CHECK (next_cursor >= 0))",
    "CREATE TABLE jobs ("
    "job_id TEXT PRIMARY KEY, job_revision INTEGER NOT NULL, state TEXT NOT NULL, "
    "cost_microusd INTEGER NOT NULL CHECK (cost_microusd >= 0), "
    "cursor INTEGER NOT NULL UNIQUE)",
    "CREATE INDEX jobs_cursor ON jobs (cursor)",
    "CREATE TABLE cost_mirror ("
    "id INTEGER PRIMARY KEY CHECK (id = 1), "
    "total_microusd INTEGER NOT NULL CHECK (total_microusd >= 0))",
)


def _hex_id(value):
    return value.encode("utf-8").hex()


def _now():
    value = int(time.time())
    return value if value >= 0 else 0


def _ensure_private_file(path):
    try:
        os.lstat(path)
        created = False
    except FileNotFoundError:
        try:
            fd = os.open(str(path),
                         os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW,
                         0o600)
            os.close(fd)
            created = True
        except FileExistsError:
            created = False
    team._require_private_file(path)
    return created


def _token_digest(credential):
    if isinstance(credential, str):
        raw = credential.encode("utf-8")
    elif isinstance(credential, bytes):
        raw = credential
    else:
        raise Denied("denied")
    if not raw or len(raw) > _MAX_TOKEN_BYTES:
        raise Denied("denied")
    return hashlib.sha256(b"factory-role-token\x00" + raw).hexdigest()


def _reference_digest(reference):
    if type(reference) is not str:
        raise protocol.ProtocolError("invalid")
    text = reference[7:] if reference.startswith("sha256:") else reference
    if len(text) != 64 or any(c not in _HEX for c in text):
        raise protocol.ProtocolError("unsupported")
    return text.lower()


class ReferenceVerifier:
    """Fail-closed verifier for content snapshots and host evidence."""

    def __init__(self, snapshot_api=None, evidence_verifier=None):
        if snapshot_api is not None:
            if not (callable(snapshot_api)
                    or hasattr(snapshot_api, "get")
                    or hasattr(snapshot_api, "read")):
                raise ValueError("invalid snapshot api")
        if evidence_verifier is not None and not callable(evidence_verifier):
            raise ValueError("evidence_verifier must be callable")
        self._snapshot_api = snapshot_api
        self._evidence_verifier = evidence_verifier

    def verify_content(self, reference, content):
        expected = _reference_digest(reference)
        if not isinstance(content, (bytes, bytearray)):
            raise protocol.ProtocolError("invalid")
        actual = hashlib.sha256(bytes(content)).hexdigest()
        if actual != expected:
            raise protocol.ProtocolError("fail")
        return actual

    def verify_snapshot(self, reference):
        api = self._snapshot_api
        if api is None:
            raise protocol.ProtocolError("unsupported")
        try:
            if hasattr(api, "get"):
                content = api.get(reference)
            elif hasattr(api, "read"):
                content = api.read(reference)
            elif callable(api):
                content = api(reference)
            else:
                raise protocol.ProtocolError("unsupported")
        except protocol.ProtocolError:
            raise
        except Exception:
            raise protocol.ProtocolError("indeterminate") from None
        return self.verify_content(reference, content)

    def verify_evidence(self, reference, evidence):
        host = self._evidence_verifier
        if host is None:
            raise protocol.ProtocolError("unsupported")
        try:
            result = host(reference, evidence)
        except Exception:
            raise protocol.ProtocolError("indeterminate") from None
        if type(result) is not bool:
            raise protocol.ProtocolError("indeterminate")
        if result is not True:
            raise protocol.ProtocolError("fail")
        return True


class _WebTeamAPI(TeamAPI):
    """Web-only TeamAPI boundary forwarding control to Service."""

    def __init__(self, service):
        self._service = service
        super().__init__(service._authenticate, service._resolve)

    def request(self, credential, tenant, project, line):
        return self._service.request(credential, tenant, project, line)

    def pending(self, *args, **kwargs):
        raise Denied("denied")

    acknowledge = pending
    admin_revoke = pending
    admin_purge = pending
    admin_delete = pending


class Service:
    """Pinned local authority composing TeamAPI, TeamBackend and Journal."""

    def __init__(self, root, projects=(), roles=(), quota_microusd=0,
                 snapshot_api=None, evidence_verifier=None,
                 attest_retired=None):
        if not (type(root) is str or isinstance(root, pathlib.Path)):
            raise ValueError("invalid root")
        root_path = pathlib.Path(root)
        if not root_path.is_absolute():
            raise ValueError("root must be absolute")
        if (type(quota_microusd) is not int or quota_microusd < 0
                or quota_microusd > _MAX_PROJECT_QUOTA):
            raise ValueError("invalid quota")
        if attest_retired is not None and not callable(attest_retired):
            raise ValueError("attest_retired must be callable")
        team._ensure_private_dir(root_path)
        self.root = root_path
        self._backends = {}
        self._held_locks = set()
        self._attest = attest_retired
        self._verifier = ReferenceVerifier(snapshot_api, evidence_verifier)
        self._init_authority()
        self._api = TeamAPI(self._authenticate, self._resolve)
        self._web_api = _WebTeamAPI(self)
        for item in projects:
            try:
                values = tuple(item)
            except Exception:
                raise ValueError("invalid project entry") from None
            if len(values) == 2:
                self.add_project(values[0], values[1], quota_microusd)
            elif len(values) == 3:
                self.add_project(values[0], values[1], values[2])
            else:
                raise ValueError("invalid project entry")
        for item in roles:
            try:
                values = tuple(item)
            except Exception:
                raise ValueError("invalid role entry") from None
            if len(values) != 5:
                raise ValueError("invalid role entry")
            self.add_role(values[0], values[1], values[2], values[3], values[4])

    @property
    def web_api(self):
        return self._web_api

    def _authority_path(self):
        return self.root / "authority.sqlite"

    def _retire_marker_path(self, tenant, project):
        """Marker is global to this private service root and tenant/project.

        Use one service root per region. Never share a service root across
        regions.
        """
        digest = hashlib.sha256(
            b"factory-retired-project\x00"
            + tenant.encode("utf-8") + b"\x00" + project.encode("utf-8")
        ).hexdigest()
        return self.root / ("retired-" + digest)

    def _retired_status(self, tenant, project):
        path = self._retire_marker_path(tenant, project)
        try:
            st = os.lstat(path)
        except FileNotFoundError:
            return False
        except OSError:
            raise Denied("denied") from None
        if (not stat.S_ISREG(st.st_mode)
                or st.st_uid != os.geteuid()
                or st.st_nlink != 1
                or st.st_size != 0
                or (st.st_mode & 0o077) != 0):
            raise Denied("denied")
        return True

    def _ensure_not_retired(self, tenant, project):
        if self._retired_status(tenant, project):
            raise Denied("denied")

    def _init_authority(self):
        path = self._authority_path()
        created = _ensure_private_file(path)
        uri = path.as_uri() + "?mode=rw"
        db = sqlite3.connect(uri, uri=True, isolation_level=None)
        try:
            db.execute("PRAGMA journal_mode=DELETE")
            db.execute("PRAGMA synchronous=FULL")
            if created:
                db.execute("BEGIN IMMEDIATE")
                try:
                    for stmt in _AUTH_SCHEMA:
                        db.execute(stmt)
                    db.execute("PRAGMA user_version=%d" % _AUTH_VERSION)
                    db.execute("COMMIT")
                except BaseException:
                    with contextlib.suppress(sqlite3.Error):
                        db.execute("ROLLBACK")
                    raise
            else:
                version = db.execute("PRAGMA user_version").fetchone()[0]
                if version == 2:
                    raise ValueError(
                        "authority schema v2 requires explicit external "
                        "reconciliation of project spending"
                    )
                if version != _AUTH_VERSION:
                    raise ValueError("unsupported authority schema")
        finally:
            db.close()

    @contextlib.contextmanager
    def _auth_tx(self, write=False):
        path = self._authority_path()
        team._require_private_file(path)
        uri = path.as_uri() + "?mode=rw"
        db = sqlite3.connect(uri, uri=True, isolation_level=None)
        with contextlib.closing(db):
            db.execute("PRAGMA synchronous=FULL")
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version != _AUTH_VERSION:
                raise ValueError("unsupported authority schema")
            if not write:
                yield db
            else:
                db.execute("BEGIN IMMEDIATE")
                try:
                    yield db
                except BaseException:
                    with contextlib.suppress(sqlite3.Error):
                        db.execute("ROLLBACK")
                    raise
                else:
                    db.execute("COMMIT")

    def _project_dir(self, tenant, project):
        if not (type(tenant) is str and protocol._id(tenant)
                and type(project) is str and protocol._id(project)):
            raise Denied("denied")
        team._require_private_dir(self.root)
        tenant_dir = self.root / _hex_id(tenant)
        project_dir = tenant_dir / _hex_id(project)
        team._require_private_dir(tenant_dir)
        team._require_private_dir(project_dir)
        return project_dir

    def _project_quota(self, tenant, project):
        with self._auth_tx(False) as db:
            row = db.execute(
                "SELECT quota_microusd FROM projects WHERE tenant=? AND project=?",
                (tenant, project),
            ).fetchone()
        if row is None:
            raise Denied("denied")
        return row[0]

    def _project_spent(self, tenant, project):
        if not (type(tenant) is str and protocol._id(tenant)
                and type(project) is str and protocol._id(project)):
            raise Denied("denied")
        with self._auth_tx(False) as db:
            row = db.execute(
                "SELECT spent_microusd FROM projects "
                "WHERE tenant=? AND project=?",
                (tenant, project),
            ).fetchone()
        if row is None:
            raise Denied("denied")
        return row[0]

    def _authority_state(self, tenant, project):
        with self._auth_tx(False) as db:
            row = db.execute(
                "SELECT quota_microusd, spent_microusd FROM projects "
                "WHERE tenant=? AND project=?",
                (tenant, project),
            ).fetchone()
        if row is None:
            raise Denied("denied")
        return row

    def add_project(self, tenant, project, quota_microusd=0):
        if not (type(tenant) is str and protocol._id(tenant)
                and type(project) is str and protocol._id(project)):
            raise ValueError("invalid tenant or project")
        if (type(quota_microusd) is not int or quota_microusd < 0
                or quota_microusd > _MAX_PROJECT_QUOTA):
            raise ValueError("invalid quota")
        self._ensure_not_retired(tenant, project)
        with self._auth_tx(False) as db:
            row = db.execute(
                "SELECT quota_microusd FROM projects WHERE tenant=? AND project=?",
                (tenant, project),
            ).fetchone()
        if row is not None:
            if row[0] != quota_microusd:
                raise protocol.ProtocolError("conflict")
            self._resolve(tenant, project)
            return True
        backend = TeamBackend(
            self.root, tenant, project,
            attest_retired=self._attest_retired_for_backend,
            journal_purge=self._journal_purge_callback,
        )
        self._ensure_queue_file(tenant, project, quota_microusd)
        try:
            with self._auth_tx(True) as db:
                db.execute(
                    "INSERT INTO projects "
                    "(tenant, project, quota_microusd, spent_microusd) "
                    "VALUES (?,?,?,0)",
                    (tenant, project, quota_microusd),
                )
        except sqlite3.IntegrityError:
            raise protocol.ProtocolError("conflict") from None
        self._backends[(tenant, project)] = backend
        return True

    def add_role(self, tenant, actor, role, token, projects):
        if not (type(tenant) is str and protocol._id(tenant)
                and type(actor) is str and protocol._id(actor)
                and type(role) is str and role in team._ROLE_ACTIONS):
            raise protocol.ProtocolError("invalid")
        if isinstance(projects, (str, bytes)):
            raise protocol.ProtocolError("invalid")
        try:
            allowed = sorted(set(projects))
        except Exception:
            raise protocol.ProtocolError("invalid") from None
        if (not allowed or len(allowed) > 128
                or not all(protocol._id(p) for p in allowed)):
            raise protocol.ProtocolError("invalid")
        try:
            digest = _token_digest(token)
        except Denied:
            raise protocol.ProtocolError("invalid") from None
        encoded = json.dumps(allowed, separators=(",", ":"))
        with self._auth_tx(True) as db:
            for project in allowed:
                pinned = db.execute(
                    "SELECT 1 FROM projects WHERE tenant=? AND project=?",
                    (tenant, project),
                ).fetchone()
                if pinned is None:
                    raise protocol.ProtocolError("scope")
            row = db.execute(
                "SELECT tenant, actor, role, projects, revoked "
                "FROM roles WHERE digest=?",
                (digest,),
            ).fetchone()
            if row is not None:
                if (row[0] == tenant and row[1] == actor and row[2] == role
                        and row[3] == encoded and row[4] == 0):
                    return True
                raise protocol.ProtocolError("conflict")
            db.execute(
                "INSERT INTO roles (digest, tenant, actor, role, projects, revoked) "
                "VALUES (?,?,?,?,?,0)",
                (digest, tenant, actor, role, encoded),
            )
        return True

    def _authenticate(self, credential):
        try:
            digest = _token_digest(credential)
        except Denied:
            raise Denied("denied") from None
        with self._auth_tx(False) as db:
            row = db.execute(
                "SELECT tenant, actor, role, projects, revoked "
                "FROM roles WHERE digest=?",
                (digest,),
            ).fetchone()
        if row is None or row[4] != 0:
            raise Denied("denied")
        tenant, actor, role, encoded, _ = row
        if not (type(tenant) is str and protocol._id(tenant)
                and type(actor) is str and protocol._id(actor)
                and type(role) is str and role in team._ROLE_ACTIONS):
            raise Denied("denied")
        try:
            projects = json.loads(encoded)
        except Exception:
            raise Denied("denied") from None
        if (type(projects) is not list or not projects
                or len(projects) > 128
                or not all(protocol._id(p) for p in projects)):
            raise Denied("denied")
        return tenant, actor, role, frozenset(projects)

    def _authorize_actor(self, tenant, project, actor, action):
        if not (type(tenant) is str and protocol._id(tenant)
                and type(project) is str and protocol._id(project)
                and type(actor) is str and protocol._id(actor)
                and type(action) is str):
            return False
        with self._auth_tx(False) as db:
            rows = db.execute(
                "SELECT role, projects FROM roles "
                "WHERE tenant=? AND actor=? AND revoked=0",
                (tenant, actor),
            ).fetchall()
        for role, encoded in rows:
            actions = team._ROLE_ACTIONS.get(role)
            if actions is None or action not in actions:
                continue
            try:
                projects = json.loads(encoded)
            except Exception:
                continue
            if (type(projects) is list and project in projects
                    and all(protocol._id(p) for p in projects)):
                return True
        return False

    def _rejection_get(self, tenant, project, receipt_id):
        with self._auth_tx(False) as db:
            row = db.execute(
                "SELECT actor, reason FROM rejections "
                "WHERE tenant=? AND project=? AND receipt_id=?",
                (tenant, project, receipt_id),
            ).fetchone()
        return row

    def _rejection_exists(self, tenant, project, receipt_id):
        return self._rejection_get(tenant, project, receipt_id) is not None

    def _rejection_record(self, tenant, project, receipt_id, actor, reason):
        with self._auth_tx(True) as db:
            row = db.execute(
                "SELECT actor, reason FROM rejections "
                "WHERE tenant=? AND project=? AND receipt_id=?",
                (tenant, project, receipt_id),
            ).fetchone()
            if row is not None:
                if row[0] == actor and row[1] == reason:
                    return True
                raise protocol.ProtocolError("conflict")
            db.execute(
                "INSERT INTO rejections "
                "(tenant, project, receipt_id, actor, reason, rejected_at) "
                "VALUES (?,?,?,?,?,?)",
                (tenant, project, receipt_id, actor, reason, _now()),
            )
        return True

    def revoke_token(self, token):
        try:
            digest = _token_digest(token)
        except Denied:
            raise protocol.ProtocolError("invalid") from None
        with self._auth_tx(True) as db:
            row = db.execute(
                "SELECT 1 FROM roles WHERE digest=?", (digest,)
            ).fetchone()
            if row is None:
                return False
            db.execute("UPDATE roles SET revoked=1 WHERE digest=?", (digest,))
        return True

    def revoke_credential(self, credential):
        return self.revoke_token(credential)

    def revoke_actor(self, tenant, actor):
        if not (type(tenant) is str and protocol._id(tenant)
                and type(actor) is str and protocol._id(actor)):
            raise protocol.ProtocolError("invalid")
        with self._auth_tx(True) as db:
            row = db.execute(
                "SELECT 1 FROM roles WHERE tenant=? AND actor=? AND revoked=0",
                (tenant, actor),
            ).fetchone()
            if row is None:
                return False
            db.execute(
                "UPDATE roles SET revoked=1 WHERE tenant=? AND actor=?",
                (tenant, actor),
            )
        return True

    def _ensure_queue_file(self, tenant, project, quota_microusd):
        project_dir = self._project_dir(tenant, project)
        path = project_dir / "queue.sqlite"
        created = _ensure_private_file(path)
        uri = path.as_uri() + "?mode=rw"
        db = sqlite3.connect(uri, uri=True, isolation_level=None)
        try:
            db.execute("PRAGMA journal_mode=DELETE")
            db.execute("PRAGMA synchronous=FULL")
            if created:
                db.execute("BEGIN IMMEDIATE")
                try:
                    for stmt in _QUEUE_SCHEMA:
                        db.execute(stmt)
                    db.execute(
                        "INSERT INTO meta "
                        "(tenant, project, quota_microusd, next_cursor) "
                        "VALUES (?,?,?,0)",
                        (tenant, project, quota_microusd),
                    )
                    db.execute(
                        "INSERT INTO cost_mirror (id, total_microusd) "
                        "VALUES (1, 0)"
                    )
                    db.execute("PRAGMA user_version=%d" % _QUEUE_VERSION)
                    db.execute("COMMIT")
                except BaseException:
                    with contextlib.suppress(sqlite3.Error):
                        db.execute("ROLLBACK")
                    raise
            else:
                version = db.execute("PRAGMA user_version").fetchone()[0]
                if version != _QUEUE_VERSION:
                    raise ValueError("unsupported queue schema")
                row = db.execute(
                    "SELECT tenant, project, quota_microusd FROM meta"
                ).fetchone()
                if (row is None or row[0] != tenant or row[1] != project
                        or row[2] != quota_microusd):
                    raise protocol.ProtocolError("conflict")
        finally:
            db.close()

    @contextlib.contextmanager
    def _queue_tx(self, tenant, project):
        path = self._project_dir(tenant, project) / "queue.sqlite"
        team._require_private_file(path)
        uri = path.as_uri() + "?mode=rw"
        db = sqlite3.connect(uri, uri=True, isolation_level=None)
        with contextlib.closing(db):
            db.execute("PRAGMA synchronous=FULL")
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version != _QUEUE_VERSION:
                raise ValueError("unsupported queue schema")
            meta = db.execute(
                "SELECT tenant, project FROM meta"
            ).fetchone()
            if meta is None or meta[0] != tenant or meta[1] != project:
                raise ValueError("queue mismatch")
            db.execute("BEGIN IMMEDIATE")
            try:
                yield db
            except BaseException:
                with contextlib.suppress(sqlite3.Error):
                    db.execute("ROLLBACK")
                raise
            else:
                db.execute("COMMIT")

    def _check_queue_sync(self, tenant, project, db, authority_state):
        quota, spent = authority_state
        meta = db.execute(
            "SELECT tenant, project, quota_microusd FROM meta"
        ).fetchone()
        if (meta is None or meta[0] != tenant or meta[1] != project
                or meta[2] != quota):
            raise protocol.ProtocolError("conflict")
        if type(spent) is not int or spent < 0 or spent > quota:
            raise protocol.ProtocolError("stale")
        has_mirror = db.execute(
            "SELECT 1 FROM sqlite_master "
            "WHERE type='table' AND name='cost_mirror'"
        ).fetchone()
        if has_mirror is None:
            total = db.execute(
                "SELECT COALESCE(SUM(cost_microusd), 0) FROM jobs"
            ).fetchone()[0]
        else:
            row = db.execute(
                "SELECT total_microusd FROM cost_mirror WHERE id=1"
            ).fetchone()
            if row is None:
                raise protocol.ProtocolError("conflict")
            total = row[0]
        if (type(total) is not int or total < 0 or total != spent):
            raise protocol.ProtocolError("stale")

    def _queue_upsert(self, tenant, project, job_id, job_revision, state,
                      cost_microusd=None):
        if not (type(job_id) is str and protocol._id(job_id)
                and protocol._positive(job_revision)
                and type(state) is str and state in _QUEUE_STATES):
            raise protocol.ProtocolError("invalid")
        if cost_microusd is not None and not protocol._uint(cost_microusd):
            raise protocol.ProtocolError("invalid")
        authority_state = self._authority_state(tenant, project)
        with self._queue_tx(tenant, project) as db:
            self._check_queue_sync(tenant, project, db, authority_state)
            row = db.execute(
                "SELECT job_revision, state, cost_microusd, cursor "
                "FROM jobs WHERE job_id=?",
                (job_id,),
            ).fetchone()
            if row is None:
                if cost_microusd is None:
                    raise protocol.ProtocolError("conflict")
                if cost_microusd != 0:
                    raise protocol.ProtocolError("invalid")
                cursor = db.execute(
                    "SELECT next_cursor FROM meta"
                ).fetchone()[0] + 1
                db.execute("UPDATE meta SET next_cursor=?", (cursor,))
                db.execute(
                    "INSERT INTO jobs "
                    "(job_id, job_revision, state, cost_microusd, cursor) "
                    "VALUES (?,?,?,?,?)",
                    (job_id, job_revision, state, cost_microusd, cursor),
                )
                return cursor
            existing_revision, existing_state, existing_cost, old_cursor = row
            if job_revision < existing_revision:
                raise protocol.ProtocolError("stale")
            if job_revision != existing_revision:
                raise protocol.ProtocolError("conflict")
            new_cost = existing_cost
            if existing_state == state and existing_cost == new_cost:
                return old_cursor
            cursor = db.execute(
                "SELECT next_cursor FROM meta"
            ).fetchone()[0] + 1
            db.execute("UPDATE meta SET next_cursor=?", (cursor,))
            db.execute(
                "UPDATE jobs SET state=?, cost_microusd=?, cursor=? "
                "WHERE job_id=?",
                (state, new_cost, cursor, job_id),
            )
            return cursor

    def _queue_add_cost(self, tenant, project, job_id, cost_microusd):
        if not (type(tenant) is str and protocol._id(tenant)
                and type(project) is str and protocol._id(project)
                and type(job_id) is str and protocol._id(job_id)
                and protocol._uint(cost_microusd)):
            raise protocol.ProtocolError("invalid")
        queue_path = self._project_dir(tenant, project) / "queue.sqlite"
        auth_path = self._authority_path()
        team._require_private_file(auth_path)
        team._require_private_file(queue_path)
        auth_uri = auth_path.as_uri() + "?mode=rw"
        queue_uri = queue_path.as_uri() + "?mode=rw"
        db = sqlite3.connect(auth_uri, uri=True, isolation_level=None)
        with contextlib.closing(db):
            mode = db.execute("PRAGMA journal_mode=DELETE").fetchone()[0]
            if str(mode).lower() != "delete":
                raise ValueError("unsupported authority journal mode")
            db.execute("PRAGMA synchronous=FULL")
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version != _AUTH_VERSION:
                raise ValueError("unsupported authority schema")
            db.execute("ATTACH DATABASE ? AS queue", (queue_uri,))
            mode = db.execute("PRAGMA queue.journal_mode=DELETE").fetchone()[0]
            if str(mode).lower() != "delete":
                raise ValueError("unsupported queue journal mode")
            db.execute("PRAGMA synchronous=FULL")
            qversion = db.execute("PRAGMA queue.user_version").fetchone()[0]
            if qversion != _QUEUE_VERSION:
                raise ValueError("unsupported queue schema")
            db.execute("PRAGMA queue.synchronous=FULL")
            qsync = db.execute("PRAGMA queue.synchronous").fetchone()[0]
            if qsync != 2:
                raise ValueError("unsupported queue synchronous")
            db.execute("BEGIN IMMEDIATE")
            try:
                project_row = db.execute(
                    "SELECT quota_microusd, spent_microusd FROM projects "
                    "WHERE tenant=? AND project=?",
                    (tenant, project),
                ).fetchone()
                if project_row is None:
                    raise Denied("denied")
                quota, spent = project_row
                if (type(quota) is not int or type(spent) is not int
                        or quota < 0 or spent < 0 or spent > quota):
                    raise protocol.ProtocolError("conflict")
                meta = db.execute(
                    "SELECT tenant, project, quota_microusd, "
                    "(SELECT COALESCE(SUM(cost_microusd), 0) FROM queue.jobs) "
                    "FROM queue.meta"
                ).fetchone()
                if (meta is None or meta[0] != tenant or meta[1] != project
                        or meta[2] != quota):
                    raise protocol.ProtocolError("conflict")
                if meta[3] != spent:
                    raise protocol.ProtocolError("stale")
                job = db.execute(
                    "SELECT cost_microusd FROM queue.jobs WHERE job_id=?",
                    (job_id,),
                ).fetchone()
                if job is None:
                    raise protocol.ProtocolError("invalid")
                old_cost = job[0]
                if type(old_cost) is not int or old_cost < 0:
                    raise protocol.ProtocolError("invalid")
                new_cost = old_cost + cost_microusd
                if new_cost > protocol._MAX_INT:
                    raise protocol.ProtocolError("invalid")
                new_spent = spent + cost_microusd
                if new_spent > protocol._MAX_INT:
                    raise protocol.ProtocolError("invalid")
                if new_spent > quota:
                    raise protocol.ProtocolError("limit")
                if cost_microusd == 0:
                    db.execute("COMMIT")
                    return new_cost
                mirror = db.execute(
                    "SELECT 1 FROM queue.sqlite_master "
                    "WHERE type='table' AND name='cost_mirror'"
                ).fetchone()
                if mirror is not None:
                    row = db.execute(
                        "SELECT total_microusd FROM queue.cost_mirror "
                        "WHERE id=1"
                    ).fetchone()
                    if row is None:
                        raise protocol.ProtocolError("conflict")
                    mirror_total = row[0]
                    if (type(mirror_total) is not int or mirror_total < 0
                            or mirror_total != spent):
                        raise protocol.ProtocolError("stale")
                next_cursor = db.execute(
                    "SELECT next_cursor FROM queue.meta"
                ).fetchone()[0]
                cursor = next_cursor + 1
                db.execute(
                    "UPDATE queue.meta SET next_cursor=?", (cursor,)
                )
                updated = db.execute(
                    "UPDATE queue.jobs SET cost_microusd=?, cursor=? "
                    "WHERE job_id=?",
                    (new_cost, cursor, job_id),
                ).rowcount
                if updated != 1:
                    raise protocol.ProtocolError("conflict")
                updated = db.execute(
                    "UPDATE projects SET spent_microusd=? "
                    "WHERE tenant=? AND project=? AND spent_microusd=?",
                    (new_spent, tenant, project, spent),
                ).rowcount
                if updated != 1:
                    raise protocol.ProtocolError("conflict")
                if mirror is not None:
                    updated = db.execute(
                        "UPDATE queue.cost_mirror SET total_microusd=? "
                        "WHERE id=1",
                        (new_spent,),
                    ).rowcount
                    if updated != 1:
                        raise protocol.ProtocolError("conflict")
                else:
                    db.execute(
                        "CREATE TABLE queue.cost_mirror ("
                        "id INTEGER PRIMARY KEY CHECK (id = 1), "
                        "total_microusd INTEGER NOT NULL "
                        "CHECK (total_microusd >= 0))"
                    )
                    db.execute(
                        "INSERT INTO queue.cost_mirror (id, total_microusd) "
                        "VALUES (1, ?)",
                        (new_spent,),
                    )
                db.execute("COMMIT")
                return new_cost
            except BaseException:
                with contextlib.suppress(sqlite3.Error):
                    db.execute("ROLLBACK")
                raise

    def _queue_list(self, tenant, project, cursor, limit, authority_state):
        with self._queue_tx(tenant, project) as db:
            self._check_queue_sync(tenant, project, db, authority_state)
            next_cursor = db.execute(
                "SELECT next_cursor FROM meta"
            ).fetchone()[0]
            if cursor > next_cursor:
                raise protocol.ProtocolError("stale")
            rows = db.execute(
                "SELECT cursor, job_id, job_revision, state, cost_microusd "
                "FROM jobs WHERE cursor>? ORDER BY cursor ASC LIMIT ?",
                (cursor, limit),
            ).fetchall()
        jobs = [
            {
                "job_id": row[1],
                "job_revision": row[2],
                "state": row[3],
                "cost_microusd": row[4],
            }
            for row in rows
        ]
        return {
            "jobs": jobs,
            "cursor": rows[-1][0] if rows else cursor,
        }

    def _resolve(self, tenant, project):
        backend, _ = self._resolved_state(tenant, project)
        return backend

    def _resolved_state(self, tenant, project):
        authority_state = self._authority_state(tenant, project)
        self._ensure_not_retired(tenant, project)
        quota = authority_state[0]
        key = (tenant, project)
        backend = self._backends.get(key)
        if backend is None:
            backend = TeamBackend(
                self.root, tenant, project,
                attest_retired=self._attest_retired_for_backend,
                journal_purge=self._journal_purge_callback,
            )
            self._backends[key] = backend
        if (type(backend) is not TeamBackend
                or backend.tenant != tenant or backend.project != project):
            raise Denied("denied")
        self._ensure_queue_file(tenant, project, quota)
        return backend, authority_state

    @contextlib.contextmanager
    def _coordinator_lock(self, tenant, project):
        key = (tenant, project)
        if key in self._held_locks:
            raise protocol.ProtocolError("conflict")
        project_dir = self._project_dir(tenant, project)
        path = project_dir / "coordinator.lock"
        try:
            fd = os.open(str(path),
                         os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW,
                         0o600)
        except OSError:
            raise PermissionError("unsafe lock file") from None
        try:
            st = os.fstat(fd)
            if (not stat.S_ISREG(st.st_mode) or st.st_uid != os.geteuid()
                    or st.st_nlink != 1 or (st.st_mode & 0o077) != 0):
                raise PermissionError("unsafe lock file")
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc:
                if exc.errno in (errno.EACCES, errno.EAGAIN):
                    raise protocol.ProtocolError("conflict") from None
                raise
            self._held_locks.add(key)
            try:
                yield
            finally:
                self._held_locks.remove(key)
                with contextlib.suppress(OSError):
                    fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)

    def _attest_retired_for_backend(self, tenant, project):
        if not callable(self._attest):
            return False
        try:
            result = self._attest(tenant, project)
        except Exception:
            return False
        return result is True

    def _journal_purge_callback(self, tenant, project, journal_path):
        try:
            if not (type(tenant) is str and protocol._id(tenant)
                    and type(project) is str and protocol._id(project)):
                return False
            expected = self._project_dir(tenant, project) / "journal.sqlite"
            path = pathlib.Path(journal_path)
            if path != expected:
                return False
            with self._queue_tx(tenant, project) as db:
                db.execute("DELETE FROM jobs")
                db.execute("UPDATE meta SET next_cursor=0")
            journal = Journal(path, project)
            if not journal.purge_retired(tenant, project, path):
                return False
            return True
        except Exception:
            return False

    def _apply_command(self, tenant, project, record, receipt):
        action = record["action"]
        actor = record["actor"]
        job_id = record["object_id"]
        expected = record["expected_revision"]
        event_id = "evt_" + hashlib.sha256(
            b"factory-command-event\x00" + receipt.encode("utf-8")
        ).hexdigest()[:40]
        journal = Journal(
            self._project_dir(tenant, project) / "journal.sqlite",
            project,
        )
        snapshot = journal.snapshot("job", job_id)
        if snapshot is not None:
            event = snapshot.get("event") if type(snapshot) is dict else None
            if type(event) is not dict:
                raise protocol.ProtocolError("invalid")
            if event.get("event_id") == event_id:
                state = event.get("state")
                revision = event.get("job_revision")
                if type(state) is not str or not protocol._positive(revision):
                    raise protocol.ProtocolError("invalid")
                expected_event = {
                    "create": ("job.accepted", "queued", 1),
                    "pause": ("job.paused", "paused", expected),
                    "resume": ("job.resumed", "queued", expected),
                    "cancel": ("job.closed", "cancelled", expected),
                }.get(action)
                if (expected_event
                        != (event.get("type"), state, revision)
                        or event.get("project_id") != project
                        or event.get("stream_kind") != "job"
                        or event.get("stream_id") != job_id
                        or event.get("job_id") != job_id
                        or event.get("actor") != actor
                        or event.get("payload_ref") != receipt
                        or "attempt_id" in event):
                    raise protocol.ProtocolError("conflict")
                cost = 0 if action == "create" else None
                self._queue_upsert(
                    tenant, project, job_id, revision, state, cost
                )
                return event
            current_state = event.get("state")
            current_revision = event.get("job_revision")
            current_seq = event.get("seq")
        else:
            event = None
            current_state = None
            current_revision = None
            current_seq = None
        if action == "create":
            if snapshot is not None or expected != 0:
                raise protocol.ProtocolError("conflict")
            seq = 1
            revision = 1
            event_type = "job.accepted"
            state = "queued"
            reason = "admitted"
            cost = 0
        else:
            if snapshot is None or current_seq is None:
                raise protocol.ProtocolError("stale")
            if (not protocol._positive(current_revision)
                    or current_revision != expected):
                raise protocol.ProtocolError("stale")
            seq = current_seq + 1
            revision = current_revision
            if action == "pause":
                if (current_state in ("delivered", "failed", "cancelled",
                                      "superseded", "paused")):
                    raise protocol.ProtocolError("conflict")
                event_type = "job.paused"
                state = "paused"
                reason = "pause"
            elif action == "resume":
                if current_state != "paused":
                    raise protocol.ProtocolError("conflict")
                event_type = "job.resumed"
                state = "queued"
                reason = "resume"
            elif action == "cancel":
                if current_state in ("delivered", "failed", "cancelled",
                                     "superseded"):
                    raise protocol.ProtocolError("conflict")
                event_type = "job.closed"
                state = "cancelled"
                reason = "cancel"
            else:
                raise protocol.ProtocolError("unsupported")
            cost = None
        event = {
            "v": 1,
            "project_id": project,
            "event_id": event_id,
            "stream_kind": "job",
            "stream_id": job_id,
            "job_id": job_id,
            "seq": seq,
            "job_revision": revision,
            "actor": actor,
            "type": event_type,
            "at": _now(),
            "state": state,
            "reason": reason,
            "payload_ref": receipt,
        }
        protocol.validate(event)
        journal.append(event, expected=seq - 1)
        self._queue_upsert(
            tenant, project, job_id, revision, state, cost
        )
        return event

    def request(self, credential, tenant, project, line):
        actor, role = self._api._authenticate_request(
            credential, tenant, project
        )
        record = protocol.decode(line, "control")
        if record["project_id"] != project or record["actor"] != actor:
            raise Denied("denied")
        action = record["action"]
        if action not in team._ROLE_ACTIONS[role]:
            raise Denied("denied")
        if action not in _SUPPORTED_ACTIONS and action not in ("get", "follow"):
            raise protocol.ProtocolError("unsupported")
        if action in _SUPPORTED_ACTIONS:
            self._resolve(tenant, project)
            with self._coordinator_lock(tenant, project):
                return self._api.request(credential, tenant, project, line)
        return self._api.request(credential, tenant, project, line)

    def pending(self, credential, tenant, project, limit=64):
        self._resolve(tenant, project)
        with self._coordinator_lock(tenant, project):
            return self._api.pending(credential, tenant, project, limit)

    def acknowledge(self, credential, tenant, project, receipt_id):
        self._resolve(tenant, project)
        with self._coordinator_lock(tenant, project):
            return self._api.acknowledge(
                credential, tenant, project, receipt_id
            )

    def process(self, credential, tenant, project, limit=64):
        if (type(limit) is not int or limit < 1
                or limit > team._MAX_PENDING):
            raise protocol.ProtocolError("limit")
        self._resolve(tenant, project)
        with self._coordinator_lock(tenant, project):
            pending = self._api.pending(
                credential, tenant, project, limit
            )
            processed = []
            for item in pending:
                receipt = item.get("receipt_id")
                record = item.get("record")
                if not (type(receipt) is str and protocol._id(receipt)
                        and type(record) is dict):
                    raise protocol.ProtocolError("invalid")
                if self._rejection_exists(tenant, project, receipt):
                    self._api.acknowledge(
                        credential, tenant, project, receipt
                    )
                    continue
                record = protocol.validate(record, "control")
                if record["project_id"] != project:
                    raise protocol.ProtocolError("scope")
                action = record["action"]
                if action not in _SUPPORTED_ACTIONS:
                    raise protocol.ProtocolError("unsupported")
                if not self._authorize_actor(
                        tenant, project, record["actor"], action):
                    raise Denied("denied")
                self._apply_command(tenant, project, record, receipt)
                self._api.acknowledge(
                    credential, tenant, project, receipt
                )
                processed.append(receipt)
            return processed

    def queue(self, credential, tenant, project, cursor=0, limit=64):
        return self._queue_access(
            credential, tenant, project, cursor, limit
        )[2]

    def _queue_access(self, credential, tenant, project, cursor=0, limit=64):
        actor, role = self._api._authenticate_request(
            credential, tenant, project
        )
        if role not in _WEB_ROLES:
            raise Denied("denied")
        if not protocol._uint(cursor):
            raise protocol.ProtocolError("invalid")
        if (type(limit) is not int or limit < 1
                or limit > _MAX_QUEUE_LIMIT):
            raise protocol.ProtocolError("limit")
        backend, authority_state = self._resolved_state(tenant, project)
        with backend._tx((0,)):
            result = self._queue_list(
                tenant, project, cursor, limit, authority_state
            )
        rechecked_actor, rechecked_role = self._api._authenticate_request(
            credential, tenant, project
        )
        if rechecked_actor != actor or rechecked_role != role:
            raise Denied("denied")
        return rechecked_actor, rechecked_role, result

    def record_cost(self, credential, tenant, project, job_id,
                    cost_microusd):
        _actor, role = self._api._authenticate_request(
            credential, tenant, project
        )
        if role not in _COST_ROLES:
            raise Denied("denied")
        backend = self._resolve(tenant, project)
        with self._coordinator_lock(tenant, project):
            with backend._tx((0,)):
                return self._queue_add_cost(
                    tenant, project, job_id, cost_microusd
                )

    def admin_reject(self, credential, tenant, project, receipt_id, reason):
        actor, role = self._api._authenticate_request(
            credential, tenant, project
        )
        if role != "admin":
            raise Denied("denied")
        if not (type(receipt_id) is str and protocol._id(receipt_id)):
            raise protocol.ProtocolError("invalid")
        if not (type(reason) is str and protocol._id(reason)):
            raise protocol.ProtocolError("invalid")
        backend = self._resolve(tenant, project)
        with self._coordinator_lock(tenant, project):
            existing = self._rejection_get(tenant, project, receipt_id)
            if existing is not None:
                if existing[0] != actor or existing[1] != reason:
                    raise protocol.ProtocolError("conflict")
            else:
                with backend._tx((0,)) as db:
                    row = db.execute(
                        "SELECT acked_at FROM commands "
                        "WHERE receipt_id=? AND project=?",
                        (receipt_id, project),
                    ).fetchone()
                if row is None:
                    raise protocol.ProtocolError("invalid")
                if row[0] is not None:
                    raise protocol.ProtocolError("conflict")
                self._rejection_record(
                    tenant, project, receipt_id, actor, reason
                )
            backend.acknowledge(receipt_id)
        return True

    def admin_revoke(self, credential, tenant, project):
        self._resolve(tenant, project)
        with self._coordinator_lock(tenant, project):
            return self._api.admin_revoke(credential, tenant, project)

    def admin_retire(self, credential, tenant, project, host_quiesced):
        _actor, role = self._api._authenticate_request(
            credential, tenant, project
        )
        if role != "admin":
            raise Denied("denied")
        if not callable(host_quiesced):
            raise protocol.ProtocolError("unsupported")
        marker = self._retire_marker_path(tenant, project)
        with self._coordinator_lock(tenant, project):
            try:
                quiesced = host_quiesced(tenant, project)
            except Exception:
                raise protocol.ProtocolError("conflict") from None
            if quiesced is not True:
                raise protocol.ProtocolError("conflict")
            self._api._require_admin(credential, tenant, project)
            try:
                fd = os.open(
                    str(marker),
                    os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW,
                    0o600,
                )
            except FileExistsError:
                try:
                    fd = os.open(
                        str(marker), os.O_RDWR | os.O_NOFOLLOW
                    )
                except OSError:
                    raise PermissionError("unsafe retire marker") from None
                try:
                    st = os.fstat(fd)
                    if (not stat.S_ISREG(st.st_mode)
                            or st.st_uid != os.geteuid()
                            or st.st_nlink != 1
                            or st.st_size != 0
                            or (st.st_mode & 0o077) != 0):
                        raise PermissionError("unsafe retire marker")
                except BaseException:
                    os.close(fd)
                    raise
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
            dir_fd = os.open(str(self.root), os.O_RDONLY)
            try:
                os.fsync(dir_fd)
            finally:
                os.close(dir_fd)
        return True

    def admin_purge(self, credential, tenant, project, host_quiesced=None):
        _actor, role = self._api._authenticate_request(
            credential, tenant, project
        )
        if role != "admin":
            raise Denied("denied")
        if not callable(self._attest):
            raise protocol.ProtocolError("unsupported")
        if self._retired_status(tenant, project):
            with self._coordinator_lock(tenant, project):
                if not self._retired_status(tenant, project):
                    raise Denied("denied")
                backend = TeamBackend(
                    self.root, tenant, project,
                    attest_retired=self._attest_retired_for_backend,
                    journal_purge=self._journal_purge_callback,
                )
                if not callable(host_quiesced):
                    raise protocol.ProtocolError("unsupported")
                try:
                    quiesced = host_quiesced(tenant, project)
                except Exception:
                    raise protocol.ProtocolError("conflict") from None
                if quiesced is not True:
                    raise protocol.ProtocolError("conflict")
                self._api._require_admin(credential, tenant, project)
                return backend.purge(
                    lambda: self._api._require_admin(
                        credential, tenant, project
                    )
                )
        self._resolve(tenant, project)
        with self._coordinator_lock(tenant, project):
            return self._api.admin_purge(credential, tenant, project)

    def admin_delete(self, credential, tenant, project):
        return self.admin_purge(credential, tenant, project)

    def verify_snapshot(self, reference):
        return self._verifier.verify_snapshot(reference)

    def verify_evidence(self, reference, evidence):
        return self._verifier.verify_evidence(reference, evidence)
