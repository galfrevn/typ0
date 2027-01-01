"""Issue adapter with signed webhooks, SQLite bindings and injected transports.

Scope and transport limits:
- No network, clock, credentials or automatic calls. The host supplies the
  webhook secret, current time, authenticated issue refetch, authoritative
  issue-to-job mapping, verified job revision callback, scoped status approval
  and GraphQL transport. Credentials and secrets are never stored.
- TeamAPI v1 is used only through the injected object's synchronous
  request(credential, tenant, project, line) method with an LF-terminated
  control frame. Authentication, resolution, persistence and retries remain
  with the host. create and cancel are explicit calls only.
- The GraphQL transport owns authentication and its endpoint. Only an exact
  pinned-scope issue state mutation is sent, once, with no retries.
- Webhooks cover signed Issue create/update events for already bound issues.
  Issue removal is not applied automatically; cancel is explicit.
- SQLite stores only one-to-one issue/job bindings and signed change dedupe.
  Failed external calls do not roll back. Invalidated decisions stay invalid
  and incomplete reservations remain closed. Local binding delivery requires
  no GitHub transport.
"""

import hashlib
import hmac
import json
import re
import sqlite3

from tools.factory import protocol as _protocol

SIGNATURE_HEADER = "Linear-Signature"
_MAX_BODY = 1 << 20
_MAX_INT = 2 ** 53 - 1
_WINDOW_MS = 60000
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}")
_HEX = re.compile(r"[0-9a-f]{64}")
_GRAPHQL = (
    "mutation IssueStatus($id: String!, $stateId: String!) {"
    " issueUpdate(id: $id, input: {stateId: $stateId}) {"
    " success issue { id state { id } } } }"
)


class AdapterError(ValueError):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


def _need(condition, code):
    if not condition:
        raise AdapterError(code)


def _id(value):
    return type(value) is str and _ID.fullmatch(value) is not None


def _positive(value):
    return type(value) is int and 0 < value <= _MAX_INT


def _pairs(items):
    obj = {}
    for key, value in items:
        _need(key not in obj, "invalid")
        obj[key] = value
    return obj


def _reject(_value):
    raise AdapterError("invalid")


def _json(raw):
    try:
        value = json.loads(
            raw.decode("utf-8"),
            object_pairs_hook=_pairs,
            parse_float=_reject,
            parse_constant=_reject,
        )
    except (UnicodeError, json.JSONDecodeError):
        raise AdapterError("invalid") from None
    return value


def verify_webhook(raw, signature, secret, now_ms):
    """Verify raw HMAC first, then the signed millisecond timestamp."""
    _need(type(raw) is bytes and len(raw) <= _MAX_BODY, "limit")
    _need(type(signature) is str and _HEX.fullmatch(signature) is not None,
          "signature")
    if type(secret) is str:
        secret = secret.encode("utf-8")
    _need(type(secret) is bytes and len(secret) > 0, "signature")
    _need(_positive(now_ms), "invalid")
    expected = hmac.new(secret, raw, hashlib.sha256).hexdigest()
    _need(hmac.compare_digest(expected, signature), "signature")
    payload = _json(raw)
    _need(type(payload) is dict, "invalid")
    timestamp = payload.get("webhookTimestamp")
    _need(type(timestamp) is int and _positive(timestamp), "expired")
    _need(abs(now_ms - timestamp) <= _WINDOW_MS, "expired")
    _need(payload.get("type") == "Issue", "unsupported")
    action = payload.get("action")
    _need(action in ("create", "update", "remove"), "unsupported")
    data = payload.get("data")
    _need(type(data) is dict and _id(data.get("id")), "invalid")
    return {
        "action": action,
        "issue_id": data["id"],
        "change_id": hashlib.sha256(raw).hexdigest(),
    }


def _issue(value, issue_id):
    _need(type(value) is dict, "unknown")
    for key in ("id", "workspace_id", "team_id", "state_id"):
        _need(_id(value.get(key)), "unknown")
    _need(value["id"] == issue_id, "conflict")
    _need(_positive(value.get("version")), "unknown")
    return {
        "id": value["id"],
        "workspace_id": value["workspace_id"],
        "team_id": value["team_id"],
        "state_id": value["state_id"],
        "version": value["version"],
    }


class IssueAdapter:
    def __init__(self, db, *, workspace_id, team_id, refetch, mapping,
                 job_revision, approve_status=None, graphql=None):
        _need(_id(workspace_id) and _id(team_id), "scope")
        _need(callable(refetch), "denied")
        _need(callable(mapping), "denied")
        _need(callable(job_revision), "denied")
        self.workspace_id = workspace_id
        self.team_id = team_id
        self.refetch = refetch
        self.mapping = mapping
        self.job_revision = job_revision
        self.approve_status = approve_status
        self.graphql = graphql
        _need(isinstance(db, sqlite3.Connection), "invalid")
        self.db = db
        db.isolation_level = None
        db.execute(
            "CREATE TABLE IF NOT EXISTS adapter_bindings ("
            "issue_id TEXT PRIMARY KEY, job_id TEXT NOT NULL,"
            "workspace_id TEXT NOT NULL, team_id TEXT NOT NULL,"
            "issue_version INTEGER NOT NULL, job_revision INTEGER NOT NULL,"
            "decision_version INTEGER NOT NULL,"
            "UNIQUE (workspace_id, team_id, job_id))"
        )
        db.execute(
            "CREATE TABLE IF NOT EXISTS adapter_seen ("
            "change_id TEXT PRIMARY KEY, issue_id TEXT NOT NULL,"
            "complete INTEGER NOT NULL)"
        )

    def _fetch(self, issue_id):
        try:
            value = self.refetch(issue_id)
        except AdapterError:
            raise
        except Exception:
            raise AdapterError("unknown") from None
        _need(value is not None, "unknown")
        issue = _issue(value, issue_id)
        _need(issue["workspace_id"] == self.workspace_id, "scope")
        _need(issue["team_id"] == self.team_id, "scope")
        return issue

    def _map(self, issue):
        try:
            job_id = self.mapping(issue["id"], dict(issue))
        except AdapterError:
            raise
        except Exception:
            raise AdapterError("unknown") from None
        _need(_id(job_id), "unknown")
        return job_id

    def _revision(self, job_id, expected, issue_id, version, cause, code):
        try:
            value = self.job_revision(
                job_id, expected, issue_id, version, cause
            )
        except AdapterError:
            raise
        except Exception:
            raise AdapterError(code) from None
        _need(type(value) is int and value <= _MAX_INT, code)
        _need(value > expected, "stale")
        return value

    def _reserve(self, change_id, issue_id):
        db = self.db
        db.execute("BEGIN IMMEDIATE")
        try:
            row = db.execute(
                "SELECT complete FROM adapter_seen WHERE change_id=?",
                (change_id,),
            ).fetchone()
            if row is not None:
                _need(row[0] == 1, "conflict")
                db.execute("COMMIT")
                return False
            db.execute(
                "INSERT INTO adapter_seen VALUES (?, ?, 0)",
                (change_id, issue_id),
            )
            db.execute("COMMIT")
            return True
        except Exception:
            db.execute("ROLLBACK")
            raise

    def _release(self, change_id):
        db = self.db
        db.execute("BEGIN IMMEDIATE")
        try:
            db.execute(
                "DELETE FROM adapter_seen WHERE change_id=? AND complete=0",
                (change_id,),
            )
            db.execute("COMMIT")
        except Exception:
            db.execute("ROLLBACK")
            raise

    def _complete(self, change_id):
        db = self.db
        db.execute("BEGIN IMMEDIATE")
        try:
            db.execute(
                "UPDATE adapter_seen SET complete=1 WHERE change_id=?",
                (change_id,),
            )
            db.execute("COMMIT")
        except Exception:
            db.execute("ROLLBACK")
            raise

    def _invalidates(self, issue_id, old_version):
        db = self.db
        db.execute("BEGIN IMMEDIATE")
        try:
            cur = db.execute(
                "UPDATE adapter_bindings SET decision_version=0 "
                "WHERE issue_id=? AND issue_version=? AND workspace_id=? "
                "AND team_id=?",
                (issue_id, old_version, self.workspace_id, self.team_id),
            )
            _need(cur.rowcount == 1, "conflict")
            db.execute("COMMIT")
        except Exception:
            db.execute("ROLLBACK")
            raise

    def _consume_decision(self, issue_id, version):
        db = self.db
        db.execute("BEGIN IMMEDIATE")
        try:
            cur = db.execute(
                "UPDATE adapter_bindings SET decision_version=0 "
                "WHERE issue_id=? AND issue_version=? AND decision_version=? "
                "AND workspace_id=? AND team_id=?",
                (issue_id, version, version, self.workspace_id,
                 self.team_id),
            )
            _need(cur.rowcount == 1, "denied")
            db.execute("COMMIT")
        except Exception:
            db.execute("ROLLBACK")
            raise

    def handle_webhook(self, raw, signature, secret, now_ms):
        event = verify_webhook(raw, signature, secret, now_ms)
        change_id = event["change_id"]
        issue_id = event["issue_id"]
        if not self._reserve(change_id, issue_id):
            return None
        kept = False
        try:
            _need(event["action"] != "remove", "unsupported")
            issue = self._fetch(issue_id)
            row = self.db.execute(
                "SELECT job_id, issue_version, job_revision "
                "FROM adapter_bindings WHERE issue_id=? AND workspace_id=? "
                "AND team_id=?",
                (issue_id, self.workspace_id, self.team_id),
            ).fetchone()
            _need(row is not None, "unknown")
            job_id, old_version, old_revision = row
            _need(self._map(issue) == job_id, "conflict")
            _need(issue["version"] >= old_version, "stale")
            if issue["version"] == old_version:
                self._complete(change_id)
                kept = True
                raise AdapterError("stale")
            self._invalidates(issue_id, old_version)
            new_revision = self._revision(
                job_id, old_revision, issue_id, issue["version"],
                change_id, "partial",
            )
            db = self.db
            db.execute("BEGIN IMMEDIATE")
            try:
                cur = db.execute(
                    "UPDATE adapter_bindings SET issue_version=?, "
                    "job_revision=?, decision_version=0 "
                    "WHERE issue_id=? AND job_id=? AND issue_version=? "
                    "AND workspace_id=? AND team_id=?",
                    (issue["version"], new_revision, issue_id, job_id,
                     old_version, self.workspace_id, self.team_id),
                )
                _need(cur.rowcount == 1, "conflict")
                cur = db.execute(
                    "UPDATE adapter_seen SET complete=1 "
                    "WHERE change_id=? AND complete=0",
                    (change_id,),
                )
                _need(cur.rowcount == 1, "conflict")
                db.execute("COMMIT")
                kept = True
            except Exception:
                db.execute("ROLLBACK")
                raise
            return {
                "issue_id": issue_id,
                "job_id": job_id,
                "issue_version": issue["version"],
                "job_revision": new_revision,
            }
        except Exception:
            if not kept:
                try:
                    self._release(change_id)
                except Exception:
                    pass
            raise

    def bind(self, issue_id, job_id):
        _need(_id(issue_id) and _id(job_id), "invalid")
        issue = self._fetch(issue_id)
        _need(self._map(issue) == job_id, "conflict")
        db = self.db
        db.execute("BEGIN IMMEDIATE")
        try:
            taken = db.execute(
                "SELECT 1 FROM adapter_bindings WHERE issue_id=? OR "
                "(workspace_id=? AND team_id=? AND job_id=?)",
                (issue_id, self.workspace_id, self.team_id, job_id),
            ).fetchone()
            _need(taken is None, "conflict")
            revision = self._revision(
                job_id, 0, issue_id, issue["version"], "bind", "unknown"
            )
            db.execute(
                "INSERT INTO adapter_bindings VALUES (?, ?, ?, ?, ?, ?, 0)",
                (issue_id, job_id, self.workspace_id, self.team_id,
                 issue["version"], revision),
            )
            db.execute("COMMIT")
        except sqlite3.IntegrityError:
            db.execute("ROLLBACK")
            raise AdapterError("conflict") from None
        except Exception:
            db.execute("ROLLBACK")
            raise
        return {"issue_id": issue_id, "job_id": job_id,
                "issue_version": issue["version"], "job_revision": revision}

    def record_decision(self, issue_id):
        issue = self._fetch(issue_id)
        row = self.db.execute(
            "SELECT job_id FROM adapter_bindings "
            "WHERE issue_id=? AND issue_version=? AND workspace_id=? "
            "AND team_id=?",
            (issue_id, issue["version"], self.workspace_id, self.team_id),
        ).fetchone()
        _need(row is not None, "stale")
        _need(self._map(issue) == row[0], "conflict")
        db = self.db
        db.execute("BEGIN IMMEDIATE")
        try:
            cur = db.execute(
                "UPDATE adapter_bindings SET decision_version=? "
                "WHERE issue_id=? AND issue_version=? AND workspace_id=? "
                "AND team_id=?",
                (issue["version"], issue_id, issue["version"],
                 self.workspace_id, self.team_id),
            )
            _need(cur.rowcount == 1, "stale")
            db.execute("COMMIT")
        except Exception:
            db.execute("ROLLBACK")
            raise

    def send_status(self, job_id, state_id):
        _need(_id(job_id) and _id(state_id), "invalid")
        _need(callable(self.approve_status) and callable(self.graphql),
              "denied")
        row = self.db.execute(
            "SELECT issue_id, issue_version, decision_version "
            "FROM adapter_bindings WHERE job_id=? AND workspace_id=? "
            "AND team_id=?",
            (job_id, self.workspace_id, self.team_id),
        ).fetchone()
        _need(row is not None, "unknown")
        issue_id, bound_version, decision = row
        issue = self._fetch(issue_id)
        _need(issue["version"] == bound_version, "stale")
        _need(self._map(issue) == job_id, "conflict")
        _need(decision == bound_version and decision > 0, "denied")
        scope = ("issue_status", self.workspace_id, self.team_id,
                 issue_id, job_id, state_id)
        try:
            approved = self.approve_status(scope)
        except Exception:
            raise AdapterError("denied") from None
        _need(approved is True, "denied")
        issue = self._fetch(issue_id)
        _need(issue["version"] == bound_version, "stale")
        _need(self._map(issue) == job_id, "conflict")
        self._consume_decision(issue_id, bound_version)
        try:
            result = self.graphql(
                _GRAPHQL, {"id": issue_id, "stateId": state_id}
            )
        except Exception:
            raise AdapterError("indeterminate") from None
        _need(type(result) is dict and not result.get("errors"),
              "indeterminate")
        data = result.get("data")
        update = data.get("issueUpdate") if type(data) is dict else None
        _need(type(update) is dict and update.get("success") is True,
              "indeterminate")
        returned = update.get("issue")
        state = returned.get("state") if type(returned) is dict else None
        _need(type(state) is dict and returned.get("id") == issue_id
              and state.get("id") == state_id, "indeterminate")
        return True

    def _team_request(self, team_api, credential, tenant, project, record):
        _need(callable(getattr(team_api, "request", None)), "denied")
        _protocol.validate(record, "control")
        line = (json.dumps(record, ensure_ascii=True, separators=(",", ":"))
                .encode("utf-8") + b"\n")
        try:
            return team_api.request(credential, tenant, project, line)
        except Exception:
            raise AdapterError("indeterminate") from None

    def create_job(self, team_api, credential, tenant, project, actor, job_id,
                   objective, origin_ref, selection, idempotency_key):
        record = {
            "v": 1, "project_id": project, "action": "create",
            "actor": actor, "object_id": job_id,
            "idempotency_key": idempotency_key, "expected_revision": 0,
            "objective": objective, "origin_ref": origin_ref,
            "selection": selection,
        }
        return self._team_request(
            team_api, credential, tenant, project, record
        )

    def cancel_job(self, team_api, credential, tenant, project, actor, job_id,
                   idempotency_key):
        _need(_id(job_id) and _id(idempotency_key), "invalid")
        row = self.db.execute(
            "SELECT issue_id, issue_version, job_revision "
            "FROM adapter_bindings WHERE job_id=? AND workspace_id=? "
            "AND team_id=?",
            (job_id, self.workspace_id, self.team_id),
        ).fetchone()
        _need(row is not None, "unknown")
        issue_id, bound_version, revision = row
        issue = self._fetch(issue_id)
        _need(issue["version"] == bound_version, "stale")
        _need(self._map(issue) == job_id, "conflict")
        db = self.db
        db.execute("BEGIN IMMEDIATE")
        try:
            cur = db.execute(
                "UPDATE adapter_bindings SET decision_version=0 "
                "WHERE job_id=? AND issue_id=? AND issue_version=? "
                "AND job_revision=? AND workspace_id=? AND team_id=?",
                (job_id, issue_id, bound_version, revision,
                 self.workspace_id, self.team_id),
            )
            _need(cur.rowcount == 1, "stale")
            db.execute("COMMIT")
        except Exception:
            db.execute("ROLLBACK")
            raise
        record = {
            "v": 1, "project_id": project, "action": "cancel",
            "actor": actor, "object_id": job_id,
            "idempotency_key": idempotency_key,
            "expected_revision": revision,
        }
        return self._team_request(
            team_api, credential, tenant, project, record
        )
