"""Loopback-only authenticated local web service.

Optional stdlib Python 3.9 server. Not launched automatically.

make_server(
        api, tenant, project, queue, html, *, port=0, learning=None,
        library=None, diff=None, access=None
    )
    Returns a bound HTTPServer (not started). Call serve_forever() yourself.
    learning enables POST /v1/learning when provided; default disabled.
    library enables POST /v1/library when provided; default disabled.

Queue contract:
    queue(credential, tenant, project, cursor, limit) -> dict
    Performs live role checks and returns
    {"jobs": [...], "cursor": int}
    where each job is exactly
    {"job_id": str, "job_revision": int, "state": str, "cost_microusd": int}.

    Optional access callback takes the same arguments as queue and returns
    (actor, role, result, answers_enabled) after a live recheck.
    X-Console-Actor and X-Console-Project opt in. X-Console-Access is
    advisory for role and job feature only.

HTTP:
    GET / -> trusted HTML with CSP (inline script/style allowed, no
        external resources, connect-src 'self'), no cache, no CORS.
    POST /v1/control -> protocol v1 control bytes (LF appended if missing),
        TeamAPI.request result or {"error": "<error>"}.
    POST /v1/queue -> JSON {"cursor": int}; queue result or
        {"error": "<error>"}.
    POST /v1/learning -> optional JSON {"actor": str, "project_id": str,
        "args": str}. Default disabled 404. Exact keys only. actor must
        match live authenticated actor; project_id pinned; same-origin auth.
        status and list require effective reader; pause, revoke, promote and
        rollback require admin alone. Coordinator rejected. Args is one strict
        ASCII string with exact commands "status", "list", "list ID",
        "pause ID", "revoke ID", "promote ID", "rollback ID GENERATION".
        IDs are string protocol IDs. GENERATION is a positive canonical decimal uint.
        Injected learning(credential, tenant, project, actor, command)
        receives the validated string directly and returns bounded nonempty
        ASCII text (<=3500). Reply {"text": str} only.
    POST /v1/library -> optional JSON {"actor": str, "project_id": str,
        "digest": str, "expected_revision": int, "action": "revoke"}.
        Default disabled 404. Exact keys only. actor and project_id are
        protocol IDs with project_id pinned; digest is 64 lowercase hex
        characters; expected_revision is a positive int <= 2**53-1.
        Same auth and CSRF checks as other POSTs. Injected
        library_revoke(credential, tenant, project, actor, digest,
        expected_revision) performs live admin, project and exact
        revision checks; only literal True replies {"ok": true}.
        Everything else fails closed.
    All POSTs require exact Host and Origin matching
    http://127.0.0.1:<port>, Authorization: Bearer <opaque ASCII>,
    Content-Type: application/json, Content-Length. No transfer encoding.

JS contract for the trusted HTML page:
    Page origin is http://127.0.0.1:<port>. At runtime obtain an opaque
    ASCII bearer token from the user; never embed it in the HTML.

    Control:
        fetch('/v1/control', {
            method: 'POST',
            headers: {'Authorization': 'Bearer ' + token,
                      'Content-Type': 'application/json'},
            body: JSON.stringify(record)
        })
        record is a valid protocol v1 control object: v=1, action, actor,
        object_id, project_id, plus action fields (idempotency_key,
        expected_revision, cursor, etc.). Success returns TeamAPI result;
        failure returns {"error": "<code>"}.

    Queue:
        fetch('/v1/queue', {
            method: 'POST',
            headers: {'Authorization': 'Bearer ' + token,
                      'Content-Type': 'application/json'},
            body: JSON.stringify({cursor: cursorValue})
        })
        cursorValue is an integer 0..2**53-1. Success returns
        {"jobs": [...], "cursor": <int>}.

    Optional POST /v1/diff accepts JSON with only six keys and max 1024 bytes.
    The keys are actor, project_id, approval, index, offset, artifact.
    An optional callback must authorize a fresh actor and project on every page.
    The callback must return the exact inspect_change page.
    Missing permission returns a generic 403 response.
    Missing credential returns 401.
    A disabled route returns 404.

    Browser sends Host and Origin automatically; both must match
    http://127.0.0.1:<port>. No cookies or credentials mode are used.
    CSP permits inline script/style for this trusted page only and
    restricts connect-src to 'self'. Do not use eval or external loads.
"""

import json
import pathlib
import threading

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import protocol
from .team import Denied, TeamAPI

__all__ = ["make_server"]

_MAX_CURSOR = protocol._MAX_INT
_QUEUE_LIMIT = 6
_MAX_BODY_CONTROL = protocol.MAX_LINE
_MAX_BODY_QUEUE = 4096
_MAX_BODY_LEARNING = _MAX_BODY_QUEUE
_MAX_BODY_LIBRARY = _MAX_BODY_QUEUE
_MAX_JOBS = 6
_MAX_THREADS = 8
_TIMEOUT = 10
_MAX_HTML = 512 * 1024
_JOB_STATES = frozenset(
    state
    for states in protocol._EVENTS["job"].values()
    for state in states.split()
)

_STATUS = {
    "invalid": 400,
    "limit": 400,
    "version": 400,
    "scope": 400,
    "unsupported": 400,
    "gap": 409,
    "conflict": 409,
    "stale": 409,
    "denied": 403,
    "expired": 401,
    "indeterminate": 500,
}

_ERROR_CODES = frozenset(_STATUS)


def _status(code):
    return _STATUS.get(code, 400)


def _safe_code(code):
    return code if type(code) is str and code in _ERROR_CODES else "invalid"


def _learning_args(args):
    if type(args) is not str or not args:
        return None
    for ch in args:
        o = ord(ch)
        if o < 0x20 or o > 0x7E:
            return None
    parts = args.split(" ")
    op = parts[0]
    if op == "status":
        return args if len(parts) == 1 else None
    if op == "list":
        if len(parts) == 1:
            return args
        if len(parts) == 2 and protocol._id(parts[1]):
            return args
        return None
    if op in ("pause", "revoke", "promote"):
        if len(parts) != 2:
            return None
        if not protocol._id(parts[1]):
            return None
        return args
    if op == "rollback":
        if len(parts) != 3:
            return None
        if not protocol._id(parts[1]):
            return None
        g = parts[2]
        if not g or any(ch < "0" or ch > "9" for ch in g):
            return None
        if g[0] == "0" and len(g) > 1:
            return None
        gen = int(g)
        if not (0 < gen <= _MAX_CURSOR):
            return None
        return args
    return None


def _digest_ok(digest):
    if type(digest) is not str or len(digest) != 64:
        return False
    for ch in digest:
        if not (("0" <= ch <= "9") or ("a" <= ch <= "f")):
            return False
    return True


def _diff_page(page, index, offset, artifact):
    keys = {
        "artifact_hash", "index", "count", "path",
        "before_size", "after_size", "offset", "before",
        "after", "next_offset", "first_changed",
        "before_end", "after_end",
    }
    if type(page) is not dict or set(page) != keys:
        return False
    p = page
    int_keys = (
        "index", "count", "offset", "before_size", "after_size",
        "first_changed", "before_end", "after_end",
    )
    int_ok = all(type(p[k]) is int for k in int_keys)
    next_ok = p["next_offset"] is None or type(p["next_offset"]) is int
    if not int_ok or not next_ok:
        return False
    if (
        p["index"] != index
        or p["offset"] != offset
        or not (0 <= p["index"] <= 255 and p["index"] < p["count"] <= 256)
        or not (0 <= p["offset"] <= 1048575)
    ):
        return False
    if not (
        0 <= p["before_size"] <= 1048576
        and 0 <= p["after_size"] <= 1048576
    ):
        return False
    fc = p["first_changed"]
    be = p["before_end"]
    ae = p["after_end"]
    if not (
        0 <= fc <= be <= p["before_size"]
        and 0 <= fc <= ae <= p["after_size"]
    ):
        return False
    if p["before_size"] - be != p["after_size"] - ae:
        return False
    m = max(p["before_size"], p["after_size"])
    if not (p["offset"] < m):
        return False
    exp = p["offset"] + 128 if p["offset"] + 128 < m else None
    if p["next_offset"] != exp:
        return False
    ah = p["artifact_hash"]
    if type(ah) is not str or not _digest_ok(ah):
        return False
    if artifact is not None and ah != artifact:
        return False
    for k, limit in (("path", 514), ("before", 515), ("after", 515)):
        v = p[k]
        if (
            type(v) is not str
            or not (1 <= len(v) <= limit)
            or any(not (32 <= ord(c) <= 126) for c in v)
        ):
            return False
    return True


def _strict_json(data):
    def pairs(p):
        out = {}
        for k, v in p:
            if k in out:
                raise ValueError
            out[k] = v
        return out

    def bad(_):
        raise ValueError

    try:
        return json.loads(
            data.decode("utf-8"),
            object_pairs_hook=pairs,
            parse_constant=bad,
        )
    except (UnicodeError, json.JSONDecodeError, ValueError, RecursionError):
        return None


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, addr, handler, *, api, tenant, project, queue,
                 html_bytes, learning=None, library=None,
                 max_threads=_MAX_THREADS, diff=None, access=None):
        self.api = api
        self.tenant = tenant
        self.project = project
        self.queue = queue
        self.html_bytes = html_bytes
        self.learning = learning
        self.library = library
        self.diff = diff
        self.access = access
        self._sem = threading.Semaphore(max_threads)
        super().__init__(addr, handler)

    def process_request(self, request, client_address):
        if not self._sem.acquire(blocking=False):
            try:
                request.sendall(
                    b"HTTP/1.0 503 Service Unavailable\r\n"
                    b"Content-Length: 0\r\n"
                    b"Connection: close\r\n\r\n"
                )
            except OSError:
                pass
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self._sem.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._sem.release()

    def handle_error(self, request, client_address):
        pass


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"
    timeout = _TIMEOUT

    def version_string(self):
        return "local"

    def log_message(self, *args):
        pass

    def handle(self):
        self.close_connection = True
        self.handle_one_request()

    def _port(self):
        return self.server.server_address[1]

    def _host(self):
        return "127.0.0.1:%d" % self._port()

    def _origin(self):
        return "http://127.0.0.1:%d" % self._port()

    def _loopback(self):
        return self.client_address[0] == "127.0.0.1"

    def _has_duplicate_headers(self):
        return any(
            len(self.headers.get_all(name, ())) > 1
            for name in ("Host", "Authorization", "Content-Length",
                         "Content-Type", "Origin",
                         "X-Console-Actor", "X-Console-Project")
        )

    def _header(self, name):
        values = self.headers.get_all(name, ())
        return values[0] if len(values) == 1 else None

    def _host_ok(self):
        return self._header("Host") == self._host()

    def _origin_ok(self):
        return self._header("Origin") == self._origin()

    def _credential(self):
        auth = self._header("Authorization")
        if auth is None or not auth.startswith("Bearer "):
            return None
        token = auth[7:]
        if not (1 <= len(token) <= 4096):
            return None
        for ch in token:
            o = ord(ch)
            if o < 0x21 or o > 0x7E:
                return None
        return token

    def _read_body(self, length):
        if length == 0:
            return b""
        chunks = []
        remaining = length
        while remaining > 0:
            chunk = self.rfile.read(remaining)
            if not chunk:
                return None
            chunks.append(chunk)
            remaining -= len(chunk)
        return b"".join(chunks)

    def _send_json(self, obj, status=200, refused=False, *, access=None):
        try:
            body = json.dumps(
                obj, separators=(",", ":"), ensure_ascii=False
            ).encode("utf-8")
        except (TypeError, ValueError):
            body = b'{"error":"indeterminate"}'
            status = 500
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
        self.send_header("Pragma", "no-cache")
        self.send_header("X-Content-Type-Options", "nosniff")
        if refused:
            self.send_header("X-Command-Refused", "denied")
        if status == 200 and access is not None:
            self.send_header("X-Console-Access", access)
        self.end_headers()
        self.wfile.write(body)

    def _error(self, code, status=None, refused=False):
        code = _safe_code(code)
        if status is None:
            status = _status(code)
        self._send_json({"error": code}, status, refused)

    def _send_html(self):
        body = self.server.html_bytes
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
        self.send_header("Pragma", "no-cache")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; script-src 'unsafe-inline'; "
            "style-src 'unsafe-inline'; connect-src 'self'; "
            "img-src 'self' data:; base-uri 'none'; "
            "form-action 'none'; frame-ancestors 'none'",
        )
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if not self._loopback():
            self._error("denied", 403)
            return
        if self._has_duplicate_headers():
            self._error("invalid", 400)
            return
        if not self._host_ok():
            self._error("invalid", 400)
            return
        if self.path != "/":
            self._error("invalid", 404)
            return
        self._send_html()

    def do_POST(self):
        if not self._loopback():
            self._error("denied", 403)
            return
        if self._has_duplicate_headers():
            self._error("invalid", 400)
            return
        if not self._host_ok() or not self._origin_ok():
            self._error("invalid", 400)
            return
        path = self.path
        allowed = ["/v1/control", "/v1/queue"]
        if self.server.learning is not None:
            allowed.append("/v1/learning")
        if self.server.library is not None:
            allowed.append("/v1/library")
        if self.server.diff is not None:
            allowed.append("/v1/diff")
        if path not in allowed:
            self._error("invalid", 404)
            return
        if "Transfer-Encoding" in self.headers:
            self._error("invalid", 400)
            return
        ctype = self._header("Content-Type")
        if ctype is None:
            self._error("invalid", 400)
            return
        if ctype.split(";", 1)[0].strip().lower() != "application/json":
            self._error("invalid", 400)
            return
        clen = self._header("Content-Length")
        if clen is None or not (1 <= len(clen) <= 16):
            self._error("invalid", 400)
            return
        if any(ch < "0" or ch > "9" for ch in clen):
            self._error("invalid", 400)
            return
        length = int(clen)
        if path == "/v1/control":
            max_len = _MAX_BODY_CONTROL
        elif path == "/v1/queue":
            max_len = _MAX_BODY_QUEUE
        elif path == "/v1/learning":
            max_len = _MAX_BODY_LEARNING
        elif path == "/v1/diff":
            max_len = 1024
        else:
            max_len = _MAX_BODY_LIBRARY
        if length > max_len:
            self._error("limit", 400)
            return
        body = self._read_body(length)
        if body is None:
            self._error("invalid", 400)
            return
        credential = self._credential()
        if credential is None:
            if path in ("/v1/learning", "/v1/library", "/v1/diff"):
                self._error("denied", 401)
            else:
                self._error("denied", 403)
            return
        if path == "/v1/control":
            self._handle_control(credential, body)
        elif path == "/v1/queue":
            self._handle_queue(credential, body)
        elif path == "/v1/learning":
            self._handle_learning(credential, body)
        elif path == "/v1/diff":
            self._handle_diff(credential, body)
        else:
            self._handle_library(credential, body)

    def _handle_control(self, credential, body):
        line = body
        if not line.endswith(b"\n"):
            line += b"\n"
        try:
            result = self.server.api.request(
                credential, self.server.tenant, self.server.project, line
            )
        except Denied:
            self._error("denied", 403)
            return
        except protocol.ProtocolError as exc:
            self._error(exc.code)
            return
        except Exception:
            self._error("indeterminate", 500)
            return
        self._send_json(result, 200)

    def _handle_queue(self, credential, body):
        req = _strict_json(body)
        if type(req) is not dict or set(req.keys()) != {"cursor"}:
            self._error("invalid", 400)
            return
        cursor = req["cursor"]
        if type(cursor) is not int or cursor < 0 or cursor > _MAX_CURSOR:
            self._error("invalid", 400)
            return
        actor_header = self._header('X-Console-Actor')
        project_header = self._header('X-Console-Project')
        opted_in = actor_header is not None or project_header is not None
        if opted_in:
            if actor_header is None or project_header is None:
                self._error("invalid", 400)
                return
            if not protocol._id(actor_header) or not protocol._id(project_header):
                self._error("invalid", 400)
                return
            if project_header != self.server.project:
                self._error("denied", 403)
                return
        access = getattr(self.server, "access", None)
        access_value = None
        try:
            if access is not None and opted_in:
                actor, role, result, answers_enabled = access(
                    credential, self.server.tenant, self.server.project,
                    cursor, _QUEUE_LIMIT)
                if (
                    type(actor) is not str
                    or not protocol._id(actor)
                    or type(role) is not str
                    or role not in ("reader", "reviewer", "operator", "admin")
                    or type(answers_enabled) is not bool
                ):
                    self._error("indeterminate", 500)
                    return
                if actor != actor_header:
                    self._error("denied", 403)
                    return
                access_value = role
                if answers_enabled and role in ("operator", "admin"):
                    access_value = role + "+answer"
            else:
                result = self.server.queue(
                    credential, self.server.tenant, self.server.project,
                    cursor, _QUEUE_LIMIT)
        except Denied:
            self._error("denied", 403)
            return
        except protocol.ProtocolError as exc:
            self._error(exc.code)
            return
        except Exception:
            self._error("indeterminate", 500)
            return
        clean = self._clean_queue(result, cursor)
        if clean is None:
            self._error("indeterminate", 500)
            return
        self._send_json(clean, 200, access=access_value)

    def _handle_learning(self, credential, body):
        req = _strict_json(body)
        if type(req) is not dict or set(req.keys()) != {
            "actor", "project_id", "args"
        }:
            self._error("invalid", 400)
            return
        actor = req["actor"]
        project_id = req["project_id"]
        args = req["args"]
        if not (type(actor) is str and protocol._id(actor)):
            self._error("invalid", 400)
            return
        if not (type(project_id) is str and protocol._id(project_id)):
            self._error("invalid", 400)
            return
        if project_id != self.server.project:
            self._error("scope", 400)
            return
        parsed = _learning_args(args)
        if parsed is None:
            self._error("invalid", 400)
            return
        try:
            auth_actor, role = self.server.api._authenticate_request(
                credential, self.server.tenant, self.server.project
            )
        except Denied:
            self._error("denied", 401)
            return
        except Exception:
            self._error("indeterminate", 500)
            return
        if auth_actor != actor:
            self._error("denied", 403)
            return
        if role == "coordinator":
            self._error("denied", 403, refused=True)
            return
        op = parsed.split(" ", 1)[0]
        if op not in ("status", "list"):
            if role != "admin":
                self._error("denied", 403, refused=True)
                return
        try:
            text = self.server.learning(
                credential, self.server.tenant, self.server.project, actor,
                parsed,
            )
        except Denied:
            self._error("denied", 403)
            return
        except protocol.ProtocolError as exc:
            self._error(exc.code)
            return
        except Exception:
            self._error("indeterminate", 500)
            return
        if not (type(text) is str and 1 <= len(text) <= 3500):
            self._error("indeterminate", 500)
            return
        for ch in text:
            o = ord(ch)
            if o > 0x7E or (o < 0x20 and ch not in ("\n", "\t")):
                self._error("indeterminate", 500)
                return
        self._send_json({"text": text}, 200)

    def _handle_diff(self, credential, body):
        if body is None:
            return self._error("invalid", 400)
        req = _strict_json(body)
        if not isinstance(req, dict) or set(req) != {
            "actor", "project_id", "approval", "index", "offset", "artifact"
        }:
            return self._error("invalid", 400)
        actor = req["actor"]
        project_id = req["project_id"]
        approval = req["approval"]
        index = req["index"]
        offset = req["offset"]
        artifact = req["artifact"]
        if not (protocol._id(actor) and protocol._id(project_id) and protocol._id(approval)):
            return self._error("invalid", 400)
        if type(index) is not int or not (0 <= index <= 255):
            return self._error("invalid", 400)
        if type(offset) is not int or not (0 <= offset <= 1048575):
            return self._error("invalid", 400)
        if artifact is None:
            if index != 0 or offset != 0:
                return self._error("invalid", 400)
        elif not _digest_ok(artifact):
            return self._error("invalid", 400)
        if project_id != self.server.project:
            return self._error("scope", 400)
        try:
            page = self.server.diff(
                credential, self.server.tenant, project_id,
                actor, approval, index, offset, artifact
            )
            ok = _diff_page(page, index, offset, artifact)
        except Denied:
            return self._error("denied", 403, refused=True)
        except Exception:
            return self._error("indeterminate", 500)
        if not ok:
            return self._error("indeterminate", 500)
        return self._send_json(page, 200)

    def _handle_library(self, credential, body):
        req = _strict_json(body)
        if type(req) is not dict or set(req.keys()) != {
            "actor", "project_id", "digest", "expected_revision", "action"
        }:
            self._error("invalid", 400)
            return
        actor = req["actor"]
        project_id = req["project_id"]
        digest = req["digest"]
        expected_revision = req["expected_revision"]
        action = req["action"]
        if not (type(actor) is str and protocol._id(actor)):
            self._error("invalid", 400)
            return
        if not (type(project_id) is str and protocol._id(project_id)):
            self._error("invalid", 400)
            return
        if project_id != self.server.project:
            self._error("scope", 400)
            return
        if not _digest_ok(digest):
            self._error("invalid", 400)
            return
        if not (type(expected_revision) is int
                and 0 < expected_revision <= _MAX_CURSOR):
            self._error("invalid", 400)
            return
        if type(action) is not str or action != "revoke":
            self._error("invalid", 400)
            return
        try:
            result = self.server.library(
                credential, self.server.tenant, self.server.project,
                actor, digest, expected_revision,
            )
        except Denied:
            self._error("denied", 403)
            return
        except protocol.ProtocolError as exc:
            self._error(exc.code)
            return
        except Exception:
            self._error("indeterminate", 500)
            return
        if result is not True:
            self._error("indeterminate", 500)
            return
        self._send_json({"ok": True}, 200)

    @staticmethod
    def _clean_queue(result, request_cursor):
        if type(result) is not dict:
            return None
        if set(result.keys()) != {"jobs", "cursor"}:
            return None
        cursor = result["cursor"]
        if (type(cursor) is not int or cursor < request_cursor
                or cursor > _MAX_CURSOR):
            return None
        jobs_in = result["jobs"]
        if type(jobs_in) is not list or len(jobs_in) > _MAX_JOBS:
            return None
        advance = cursor - request_cursor
        if not jobs_in:
            if advance != 0:
                return None
        elif advance < len(jobs_in):
            return None
        jobs = []
        seen = set()
        for job in jobs_in:
            if type(job) is not dict:
                return None
            if set(job.keys()) != {
                "job_id", "job_revision", "state", "cost_microusd"
            }:
                return None
            job_id = job["job_id"]
            job_revision = job["job_revision"]
            state = job["state"]
            cost = job["cost_microusd"]
            if not (type(job_id) is str and protocol._id(job_id)):
                return None
            if job_id in seen:
                return None
            seen.add(job_id)
            if not (type(job_revision) is int and 0 < job_revision <= _MAX_CURSOR):
                return None
            if type(state) is not str or state not in _JOB_STATES:
                return None
            if not (type(cost) is int and 0 <= cost <= _MAX_CURSOR):
                return None
            jobs.append({
                "job_id": job_id,
                "job_revision": job_revision,
                "state": state,
                "cost_microusd": cost,
            })
        return {"jobs": jobs, "cursor": cursor}


def make_server(api, tenant, project, queue, html, *, port=0, learning=None,
                library=None, diff=None, access=None):
    """Create a bound loopback server. Not started automatically."""
    if not isinstance(api, TeamAPI):
        raise ValueError("api must be TeamAPI")
    if not (type(tenant) is str and protocol._id(tenant)
            and type(project) is str and protocol._id(project)):
        raise ValueError("invalid tenant or project")
    if not callable(queue):
        raise ValueError("queue must be callable")
    if learning is not None and not callable(learning):
        raise ValueError("learning must be callable")
    if library is not None and not callable(library):
        raise ValueError("library must be callable")
    if diff is not None and not callable(diff):
        raise ValueError("diff must be callable")
    if access is not None and not callable(access):
        raise ValueError("access must be callable")
    if type(port) is not int or port < 0 or port > 65535 or port == 80:
        raise ValueError("invalid port")
    if isinstance(html, (str, pathlib.Path)):
        with pathlib.Path(html).open("rb") as handle:
            html_bytes = handle.read(_MAX_HTML + 1)
    elif type(html) is bytes:
        html_bytes = html
    else:
        raise ValueError("invalid html")
    if len(html_bytes) > _MAX_HTML:
        raise ValueError("invalid html")
    return _Server(
        ("127.0.0.1", port),
        _Handler,
        api=api,
        tenant=tenant,
        project=project,
        queue=queue,
        html_bytes=html_bytes,
        learning=learning,
        library=library,
        diff=diff,
        access=access,
    )
