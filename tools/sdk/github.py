"""Focused GitHub connector for canonical issue jobs and reference PR delivery.

Public API:
  GitHubConnector(transport, team_api, secret, pins, ledger_path,
                  map_issue, is_loop, approve_delivery, map_merge, now=None)
  handle_issue(headers, raw_body)
  retry_issue(headers, raw_body)
  deliver_pull_request(request)
  reconcile_delivery(key)
  reconcile_merge(key, verify)
  handle_pull_request(headers, raw_body)

transport(method, path, query, body) returns (status, headers, body).
body is bytes or None. No network access is performed here.
secret is bytes or a zero-argument callable supplied by the host.
pins is {installation_id: {repo_id: (owner, name)}}.
map_issue receives (installation_id, repo, latest_issue) after a fresh
REST read. It verifies trusted state and returns a mapping with tenant,
project, credential, actor, objective, origin_ref, selection and optional
object_id, or None. The connector never authorizes from webhook body users.
retry_issue requires explicit authorization, a stopped prior attempt and the original durable TeamAPI inbox.
is_loop receives (event, installation_id, repo_id, payload) and returns bool.
approve_delivery receives a request copy and returns bool at the live boundary.
map_merge receives (installation_id, repo, pull_request, merge_commit_sha).
It returns {project_id, job_id, reverted} or None. reverted is trusted only
from this host attestation, never from PR text or commit messages.
reconcile_merge verifies a recorded merge from trusted current state.
Immutable identity is project, job, PR number and merge SHA. The reverted flag may change.

Limits: webhook bodies up to 1 MiB; list uses one page of 2. Ambiguous or
truncated list results remain uncertain and never trigger a PR POST retry.
The SQLite ledger must be on an absolute private path controlled by the host.
"""
import hashlib
import hmac
import json
import os
import re
import sqlite3
import stat
import time
from urllib.parse import quote, urlsplit
from tools.sdk import _webhook

MAX_BODY = 1 << 20
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}")
_NAME = re.compile(r"[A-Za-z0-9_.-]{1,128}")
_SHA = re.compile(r"[0-9a-f]{40}")
_MERGE_KEY = re.compile(r"mg:[0-9a-f]{64}")
_SIG = re.compile(r"sha256=[0-9a-f]{64}")


class ConnectorError(Exception):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


def _require(ok, code="invalid"):
    if not ok:
        raise ConnectorError(code)


def _private_parent(path):
    parent = os.path.dirname(path)
    _require(bool(parent), "scope")
    try:
        pst = os.stat(parent)
    except OSError:
        raise ConnectorError("scope") from None
    _require(stat.S_ISDIR(pst.st_mode), "scope")
    _require(pst.st_uid == os.geteuid(), "scope")
    _require((pst.st_mode & 0o077) == 0, "scope")


def _private_file(path):
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        try:
            fd = os.open(
                path,
                os.O_CREAT | os.O_EXCL | os.O_WRONLY
                | getattr(os, "O_NOFOLLOW", 0),
                0o600)
        except FileExistsError:
            pass
        except OSError:
            raise ConnectorError("scope") from None
        else:
            os.close(fd)
        try:
            st = os.lstat(path)
        except OSError:
            raise ConnectorError("scope") from None
    except OSError:
        raise ConnectorError("scope") from None
    _require(stat.S_ISREG(st.st_mode), "scope")
    _require(st.st_uid == os.geteuid(), "scope")
    _require(st.st_nlink == 1, "scope")
    _require((st.st_mode & 0o077) == 0, "scope")


def _uint(v):
    return type(v) is int and 0 <= v <= 2**53 - 1


def _pos(v):
    return _uint(v) and v > 0


def _sid(v):
    return type(v) is str and _ID.fullmatch(v) is not None


def _branch(v):
    if type(v) is not str or not 1 <= len(v) <= 255 or v != v.strip():
        return False
    if ".." in v or v.startswith("/") or v.endswith("/") or "@{" in v:
        return False
    bad = set(" ~^:?*[\\")
    return all(c.isprintable() and c not in bad for c in v)


def _title(v):
    return (type(v) is str and 0 < len(v) <= 256 and v.strip()
            and all(c.isprintable() or c in "\n\t" for c in v))


def _body(v):
    return (type(v) is str and len(v) <= 65536
            and all(c.isprintable() or c in "\n\t" for c in v))


def _tenant(v):
    return (type(v) is str and 1 <= len(v) <= 128
            and all(c.isprintable() for c in v))


def _key(prefix, *parts):
    raw = "\0".join(str(p) for p in parts).encode("utf-8")
    return prefix + ":" + hashlib.sha256(raw).hexdigest()


class _Ledger:
    def __init__(self, path, now):
        _require(type(path) is str and os.path.isabs(path), "scope")
        _private_parent(path)
        _private_file(path)
        self.now = now
        self.db = sqlite3.connect(path, timeout=30)
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS ledger("
            "kind TEXT NOT NULL, key TEXT NOT NULL, state TEXT NOT NULL,"
            "installation_id INTEGER, repo_id INTEGER, head TEXT, base TEXT,"
            "sha TEXT, pr_number INTEGER, result TEXT, updated_at INTEGER,"
            "PRIMARY KEY(kind,key))")
        self.db.commit()

    def get(self, kind, key):
        row = self.db.execute(
            "SELECT state,installation_id,repo_id,head,base,sha,pr_number,"
            "result,updated_at FROM ledger WHERE kind=? AND key=?",
            (kind, key)).fetchone()
        if row is None:
            return None
        keys = ("state", "installation_id", "repo_id", "head", "base",
                "sha", "pr_number", "result", "updated_at")
        out = dict(zip(keys, row))
        out["result"] = json.loads(out["result"]) if out["result"] else {}
        return out

    def insert(self, kind, key, state, installation_id=None, repo_id=None,
               head=None, base=None, sha=None, result=None):
        cur = self.db.execute(
            "INSERT OR IGNORE INTO ledger(kind,key,state,installation_id,"
            "repo_id,head,base,sha,result,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (kind, key, state, installation_id, repo_id, head, base, sha,
             json.dumps(result or {}, separators=(",", ":")), int(self.now())))
        self.db.commit()
        return cur.rowcount == 1

    def update(self, kind, key, state, result=None, pr_number=None):
        self.db.execute(
            "UPDATE ledger SET state=?,result=?,"
            "pr_number=COALESCE(?,pr_number),updated_at=? "
            "WHERE kind=? AND key=?",
            (state, json.dumps(result or {}, separators=(",", ":")),
             pr_number, int(self.now()), kind, key))
        self.db.commit()

    def update_if_not_final(self, kind, key, state, result=None,
                            pr_number=None):
        cur = self.db.execute(
            "UPDATE ledger SET state=?,result=?,"
            "pr_number=COALESCE(?,pr_number),updated_at=? "
            "WHERE kind=? AND key=? "
            "AND state NOT IN ('recorded','failed')",
            (state, json.dumps(result or {}, separators=(",", ":")),
             pr_number, int(self.now()), kind, key))
        self.db.commit()
        return cur.rowcount == 1

    def finish_issue(self, key, state):
        updated_at = int(self.now())
        cur = self.db.execute(
            "UPDATE ledger SET state=?, updated_at=? "
            "WHERE kind='issue' AND key=? AND state IN ('intent','uncertain')",
            (state, updated_at, key),
        )
        self.db.commit()
        if cur.rowcount == 1:
            return state
        return self.get("issue", key)["state"]


class GitHubConnector:
    def __init__(self, *, transport, team_api, secret, pins, ledger_path,
                 map_issue, is_loop, approve_delivery, map_merge, now=None):
        _require(callable(transport), "invalid")
        _require(callable(getattr(team_api, "request", None)), "invalid")
        _require(type(secret) is bytes or callable(secret), "invalid")
        _require(all(callable(x) for x in
                     (map_issue, is_loop, approve_delivery, map_merge)),
                 "invalid")
        self.transport = transport
        self.team_api = team_api
        self.secret = secret
        self.map_issue = map_issue
        self.is_loop = is_loop
        self.approve_delivery = approve_delivery
        self.map_merge = map_merge
        self.now = now or time.time
        self.pins = {}
        for iid, repos in pins.items():
            _require(_pos(iid) and type(repos) is dict, "scope")
            clean = {}
            for rid, value in repos.items():
                _require(_pos(rid) and type(value) in (tuple, list)
                         and len(value) == 2, "scope")
                owner, name = value
                _require(type(owner) is str and type(name) is str
                         and _NAME.fullmatch(owner) and _NAME.fullmatch(name),
                         "scope")
                clean[rid] = (owner, name)
            self.pins[iid] = clean
        self.ledger = _Ledger(ledger_path, self.now)

    def _pin(self, iid, rid):
        pair = self.pins.get(iid, {}).get(rid)
        _require(pair is not None, "scope")
        return pair

    def _path(self, iid, rid, suffix):
        owner, name = self._pin(iid, rid)
        return "/repos/%s/%s%s" % (quote(owner, safe=""),
                                   quote(name, safe=""), suffix)

    def _call(self, method, path, query, body=None):
        result = self.transport(method, path, query or {}, body)
        _require(type(result) is tuple and len(result) == 3,
                 "indeterminate")
        status, headers, data = result
        _require(type(status) is int and type(headers) is dict
                 and (data is None or type(data) is bytes), "indeterminate")
        return status, headers, data

    def _json(self, data):
        _require(type(data) is bytes and data, "indeterminate")
        try:
            return _webhook.loads(data)
        except (UnicodeError, ValueError):
            raise ConnectorError("indeterminate") from None

    def _one_header(self, headers, name):
        _require(type(headers) is dict, "denied")
        found = []
        for key, value in headers.items():
            if type(key) is str and key.lower() == name:
                found.append(value)
        _require(len(found) == 1 and type(found[0]) is str, "denied")
        return found[0]

    def _verified(self, headers, raw, event):
        _require(type(raw) is bytes and len(raw) <= MAX_BODY, "limit")
        signature = self._one_header(headers, "x-hub-signature-256")
        _require(_SIG.fullmatch(signature) is not None, "denied")
        secret = self.secret() if callable(self.secret) else self.secret
        _require(type(secret) is bytes and secret, "denied")
        expected = "sha256=" + hmac.new(
            secret, raw, hashlib.sha256).hexdigest()
        _require(hmac.compare_digest(signature, expected), "denied")
        _require(self._one_header(headers, "x-github-event") == event,
                 "unsupported")
        try:
            payload = _webhook.loads(raw)
        except (UnicodeError, ValueError):
            raise ConnectorError("invalid") from None
        _require(type(payload) is dict, "invalid")
        return payload

    def _identity(self, payload):
        inst = payload.get("installation")
        repo = payload.get("repository")
        _require(type(inst) is dict and type(repo) is dict, "scope")
        iid, rid = inst.get("id"), repo.get("id")
        _require(_pos(iid) and _pos(rid), "scope")
        owner, name = self._pin(iid, rid)
        return iid, rid, owner, name

    def _loop(self, event, iid, rid, payload):
        loop = self.is_loop(event, iid, rid, payload)
        _require(type(loop) is bool, "indeterminate")
        return loop

    def _issue_control(self, headers, raw, retry):
        payload = self._verified(headers, raw, "issues")
        if payload.get("action") != "opened":
            return {"ignored": "action"}
        iid, rid, owner, name = self._identity(payload)
        if self._loop("issues", iid, rid, payload):
            return {"ignored": "loop"}
        issue = payload.get("issue")
        _require(type(issue) is dict, "invalid")
        issue_id, number = issue.get("id"), issue.get("number")
        _require(_pos(issue_id) and _pos(number), "invalid")
        key = _key("gh", iid, rid, issue_id, "opened")
        old = self.ledger.get("issue", key)
        if retry:
            _require(old is not None, "unknown")
            if old["state"] == "created":
                return {"key": key, "state": "created"}
            _require(old["state"] in ("intent", "uncertain"), "conflict")
        elif old:
            return {"key": key, "state": old["state"]}
        status, _, data = self._call(
            "GET", self._path(iid, rid, "/issues/%d" % number), {}, None)
        _require(status == 200, "indeterminate")
        latest = self._json(data)
        _require(type(latest) is dict, "indeterminate")
        _require(type(latest.get("id")) is int
                 and type(latest.get("number")) is int
                 and latest.get("id") == issue_id and latest.get("number") == number
                 and latest.get("state") == "open", "stale")
        repo_url = latest.get("repository_url")
        _require(type(repo_url) is str, "scope")
        parts = urlsplit(repo_url)
        _require(parts.scheme in ("http", "https") and parts.netloc, "scope")
        _require(parts.path == "/repos/%s/%s" % (owner, name), "scope")
        _require(not parts.query and not parts.fragment, "scope")
        mapping = self.map_issue(
            iid, {"id": rid, "owner": owner, "name": name}, latest)
        if mapping is None:
            return {"ignored": "unmapped"}
        _require(type(mapping) is dict, "invalid")
        tenant = mapping.get("tenant")
        project = mapping.get("project")
        credential = mapping.get("credential")
        actor = mapping.get("actor")
        objective = mapping.get("objective")
        origin_ref = mapping.get("origin_ref")
        selection = mapping.get("selection")
        object_id = mapping.get("object_id", "gh:%d:%d" % (rid, issue_id))
        _require(_tenant(tenant) and _sid(project) and credential is not None
                 and _sid(actor) and _sid(object_id) and _sid(origin_ref)
                 and _sid(selection), "invalid")
        _require(type(objective) is str and 0 < len(objective) <= 8192
                 and objective.strip(), "invalid")
        record = {
            "v": 1, "project_id": project, "action": "create",
            "actor": actor, "object_id": object_id,
            "idempotency_key": key, "expected_revision": 0,
            "objective": objective, "origin_ref": origin_ref,
            "selection": selection,
        }
        line = json.dumps(record, separators=(",", ":"), sort_keys=True) + "\n"
        digest = _key("req", tenant, number, line)
        binding = {"digest": digest}
        if retry:
            prior = old.get("result")
            _require(type(prior) is dict and prior == binding, "conflict")
            current = self.ledger.get("issue", key)
            _require(current is not None, "unknown")
            if current["state"] == "created":
                return {"key": key, "state": "created"}
            _require(current["state"] in ("intent", "uncertain"), "conflict")
            _require(current.get("result") == binding, "conflict")
        else:
            if not self.ledger.insert("issue", key, "intent", iid, rid,
                                      result=binding):
                old = self.ledger.get("issue", key)
                return {"key": key, "state": old["state"]}
        try:
            receipt = self.team_api.request(credential, tenant, project,
                                            line.encode("utf-8"))
        except Exception:
            receipt = None
        state = "created" if receipt is not None and _sid(receipt) else "uncertain"
        return {"key": key, "state": self.ledger.finish_issue(key, state)}

    def handle_issue(self, headers, raw):
        return self._issue_control(headers, raw, False)

    def retry_issue(self, headers, raw):
        """Explicit retry for prior intent or uncertain issue create.

        Caller must quiesce the original attempt and authorize the retry.
        """
        return self._issue_control(headers, raw, True)

    def _branch_sha(self, iid, rid, branch):
        path = self._path(iid, rid, "/git/ref/heads/" +
                          quote(branch, safe="/"))
        status, _, data = self._call("GET", path, {}, None)
        _require(status == 200, "stale")
        ref = self._json(data)
        _require(type(ref) is dict and type(ref.get("object")) is dict,
                 "stale")
        _require(ref.get("ref") == "refs/heads/" + branch, "stale")
        return ref["object"].get("sha")

    def _candidate(self, pr, rid, branch, base):
        head, base_obj = pr.get("head"), pr.get("base")
        if type(head) is not dict or type(base_obj) is not dict:
            return False
        hrepo, brepo = head.get("repo"), base_obj.get("repo")
        if type(hrepo) is not dict or type(brepo) is not dict:
            return False
        hid, bid = hrepo.get("id"), brepo.get("id")
        if type(hid) is not int or type(bid) is not int:
            return False
        return (head.get("ref") == branch and base_obj.get("ref") == base
                and hid == rid and bid == rid)

    def _find_pull(self, iid, rid, branch, base, sha):
        owner, _ = self._pin(iid, rid)
        query = {"state": "all", "head": owner + ":" + branch,
                 "base": base, "per_page": 2}
        status, headers, data = self._call(
            "GET", self._path(iid, rid, "/pulls"), query, None)
        _require(status == 200, "indeterminate")
        if headers:
            for k in headers:
                if (type(k) is not str or not k or k.lower() == "link"
                        or not k.isascii() or not k.isprintable()
                        or ' ' in k):
                    return "uncertain", None
        items = self._json(data)
        _require(type(items) is list, "indeterminate")
        if not items:
            return "none", None
        if len(items) == 1 and self._pr_matches(items[0], rid, branch, base, sha):
            return "match", items[0]
        return "uncertain", None

    def _pr_matches(self, pr, rid, branch, base, sha):
        return (type(pr) is dict and _pos(pr.get("number"))
                and self._candidate(pr, rid, branch, base)
                and pr.get("head", {}).get("sha") == sha)

    def _pr_result(self, pr):
        out = {"pr_number": pr["number"]}
        if type(pr.get("html_url")) is str:
            out["pr_url"] = pr["html_url"]
        return out

    def _view(self, key, row):
        out = {"key": key, "state": row["state"]}
        out.update(row.get("result") or {})
        return out

    def _updated(self, key, state, result=None, pr_number=None):
        if self.ledger.update_if_not_final("pr", key, state, result,
                                           pr_number):
            data = {"key": key, "state": state}
            if result is not None and not (
                    state == "uncertain" and "reason" in result):
                data.update(result)
            return data
        return self._pr_conflict(key)

    def _pr_conflict(self, key):
        row = self.ledger.get("pr", key)
        if row is not None and row["state"] in ("recorded", "failed"):
            return self._view(key, row)
        return {"key": key, "state": "uncertain"}

    def _record_found(self, key, iid, rid, branch, base, sha, pr,
                      insert=False):
        result = self._pr_result(pr)
        if insert and self.ledger.get("pr", key) is None:
            if self.ledger.insert("pr", key, "recorded", iid, rid, branch,
                                  base, sha, result):
                return {"key": key, "state": "recorded", **result}
        return self._updated(key, "recorded", result, pr["number"])

    def _reconcile_row(self, key, row):
        iid, rid = row["installation_id"], row["repo_id"]
        head, base, sha = row["head"], row["base"], row["sha"]
        try:
            outcome, pr = self._find_pull(iid, rid, head, base, sha)
        except Exception:
            return self._updated(key, "uncertain")
        if outcome == "match":
            return self._record_found(key, iid, rid, head, base, sha, pr)
        return self._updated(key, "uncertain")

    def _approved(self, request):
        ok = self.approve_delivery(dict(request))
        _require(type(ok) is bool, "indeterminate")
        return ok

    def deliver_pull_request(self, request):
        _require(type(request) is dict, "invalid")
        request = dict(request)
        iid = request.get("installation_id")
        rid = request.get("repo_id")
        project = request.get("project_id")
        job = request.get("job_id")
        branch = request.get("branch")
        base = request.get("base")
        sha = request.get("sha")
        title = request.get("title")
        body = request.get("body", "")
        _require(_pos(iid) and _pos(rid) and _sid(project) and _sid(job)
                 and _branch(branch) and _branch(base)
                 and type(sha) is str and _SHA.fullmatch(sha)
                 and _title(title) and _body(body), "invalid")
        self._pin(iid, rid)
        key = _key("pr", iid, rid, project, job, base, branch, sha)
        row = self.ledger.get("pr", key)
        if row is not None:
            if row["state"] in ("recorded", "failed"):
                return self._view(key, row)
            if row["state"] == "uncertain":
                return self._reconcile_row(key, row)
            return {"key": key, "state": "uncertain"}
        try:
            current = self._branch_sha(iid, rid, branch)
        except Exception:
            return {"key": key, "state": "indeterminate"}
        if current != sha:
            return {"key": key, "state": "stale"}
        outcome, pr = self._find_pull(iid, rid, branch, base, sha)
        if outcome == "uncertain":
            if self.ledger.insert("pr", key, "uncertain", iid, rid, branch,
                                  base, sha, {"reason": "list_uncertain"}):
                return {"key": key, "state": "uncertain"}
            return self._pr_conflict(key)
        if outcome == "match":
            return self._record_found(key, iid, rid, branch, base, sha, pr,
                                      insert=True)
        if not self._approved(request):
            return {"key": key, "state": "denied"}
        if not self.ledger.insert("pr", key, "intent", iid, rid, branch,
                                  base, sha):
            return self._pr_conflict(key)
        try:
            if self._branch_sha(iid, rid, branch) != sha:
                return self._updated(key, "failed", {"reason": "stale"})
        except Exception:
            return self._updated(key, "failed", {"reason": "branch_read_failed"})
        if not self._approved(request):
            return self._updated(key, "failed", {"reason": "denied"})
        row = self.ledger.get("pr", key)
        if row is None or row["state"] != "intent":
            if row is not None and row["state"] in ("recorded", "failed"):
                return self._view(key, row)
            return {"key": key, "state": "uncertain"}
        posted = {"title": title, "body": body, "head": branch, "base": base}
        if request.get("draft") is True:
            posted["draft"] = True
        try:
            status, _, data = self._call(
                "POST", self._path(iid, rid, "/pulls"), {},
                json.dumps(posted, separators=(",", ":")).encode("utf-8"))
        except Exception:
            return self._updated(
                key, "uncertain", {"reason": "post_response_lost"})
        if status == 201:
            try:
                pr = self._json(data)
            except Exception:
                return self._updated(
                    key, "uncertain",
                    {"reason": "post_body_unreadable"})
            if not self._pr_matches(pr, rid, branch, base, sha):
                return self._updated(
                    key, "uncertain", {"reason": "post_mismatch"})
            return self._record_found(key, iid, rid, branch, base, sha, pr)
        if status in (400, 401, 403, 404, 422):
            return self._updated(key, "failed", {"status": status})
        return self._updated(key, "uncertain", {"status": status})

    def reconcile_delivery(self, key):
        _require(type(key) is str, "invalid")
        row = self.ledger.get("pr", key)
        _require(row is not None, "invalid")
        if row["state"] in ("recorded", "failed"):
            return self._view(key, row)
        return self._reconcile_row(key, row)

    def handle_pull_request(self, headers, raw):
        payload = self._verified(headers, raw, "pull_request")
        if payload.get("action") != "closed":
            return {"ignored": "action"}
        pr = payload.get("pull_request")
        if type(pr) is not dict or pr.get("merged") is not True:
            return {"ignored": "not_merged"}
        iid, rid, owner, name = self._identity(payload)
        if self._loop("pull_request", iid, rid, payload):
            return {"ignored": "loop"}
        number, sha = pr.get("number"), pr.get("merge_commit_sha")
        _require(_pos(number) and type(sha) is str
                 and _SHA.fullmatch(sha), "invalid")
        key = _key("mg", iid, rid, number, sha)
        old = self.ledger.get("merge", key)
        if old:
            return self._view(key, old)
        mapping = self.map_merge(
            iid, {"id": rid, "owner": owner, "name": name}, pr, sha)
        if mapping is None:
            if self.ledger.insert("merge", key, "ignored", iid, rid):
                return {"key": key, "state": "ignored"}
            return self._view(key, self.ledger.get("merge", key))
        _require(type(mapping) is dict and _sid(mapping.get("project_id"))
                 and _sid(mapping.get("job_id")), "invalid")
        reverted = mapping.get("reverted", False)
        _require(type(reverted) is bool, "invalid")
        result = {
            "project_id": mapping["project_id"],
            "job_id": mapping["job_id"],
            "pr_number": number,
            "merge_commit_sha": sha,
            "reverted": reverted,
        }
        if self.ledger.insert("merge", key, "recorded", iid, rid,
                              result=result):
            out = {"key": key, "state": "recorded"}
            out.update(result)
            return out
        return self._view(key, self.ledger.get("merge", key))

    def reconcile_merge(self, key, verify):
        _require(type(key) is str and _MERGE_KEY.fullmatch(key) is not None
                 and callable(verify), "invalid")
        row = self.ledger.get("merge", key)
        result = row.get("result") if row else None
        if (row is None or row["state"] != "recorded"
                or type(result) is not dict):
            return {"key": key, "state": "indeterminate"}
        iid, rid = row["installation_id"], row["repo_id"]
        project_id, job_id, pr_number, merge_sha, recorded_reverted = [
            result.get(name) for name in
            ("project_id", "job_id", "pr_number",
             "merge_commit_sha", "reverted")]
        if not (_pos(iid) and _pos(rid) and _sid(project_id)
                and _sid(job_id) and _pos(pr_number)
                and type(merge_sha) is str and _SHA.fullmatch(merge_sha)
                and type(recorded_reverted) is bool
                and _key("mg", iid, rid, pr_number, merge_sha) == key):
            return {"key": key, "state": "indeterminate"}
        identity = (project_id, job_id, pr_number, merge_sha)
        try:
            owner, name = self._pin(iid, rid)
            verified = verify(
                iid, {"id": rid, "owner": owner, "name": name},
                dict(result))
        except Exception:
            return {"key": key, "state": "indeterminate"}
        if type(verified) is not dict:
            return {"key": key, "state": "indeterminate"}
        snapshot = dict(verified)
        fields = ("project_id", "job_id", "pr_number",
                  "merge_commit_sha", "head_sha", "reverted")
        if not (set(snapshot) == set(fields)
                and _sid(snapshot["project_id"])
                and _sid(snapshot["job_id"])
                and _pos(snapshot["pr_number"])
                and type(snapshot["merge_commit_sha"]) is str
                and _SHA.fullmatch(snapshot["merge_commit_sha"])
                and type(snapshot["head_sha"]) is str
                and _SHA.fullmatch(snapshot["head_sha"])
                and type(snapshot["reverted"]) is bool
                and (snapshot["project_id"], snapshot["job_id"],
                     snapshot["pr_number"], snapshot["merge_commit_sha"])
                == identity
                and not (snapshot["reverted"]
                         and snapshot["head_sha"] == merge_sha)):
            return {"key": key, "state": "indeterminate"}
        return {"key": key, "state": "verified",
                "project_id": snapshot["project_id"],
                "job_id": snapshot["job_id"],
                "pr_number": snapshot["pr_number"],
                "merge_commit_sha": snapshot["merge_commit_sha"],
                "head_sha": snapshot["head_sha"],
                "reverted": snapshot["reverted"]}
