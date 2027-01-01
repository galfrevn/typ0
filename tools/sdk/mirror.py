import hashlib
import json
import re
import sqlite3

__all__ = ["Mirror", "MirrorError"]

_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}")
_MAX_INT = 2 ** 53 - 1
_LINK_COLS = (
    "link_id, tenant, project, job_id, github_repo_id, github_issue_id,"
    " linear_workspace_id, linear_team_id, linear_issue_id, canonical,"
    " github_version, github_state, linear_version, linear_state,"
    " canonical_version, canonical_state, job_revision"
)


class MirrorError(ValueError):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


def _need(condition, code):
    if not condition:
        raise MirrorError(code)


def _id(value):
    return type(value) is str and _ID.fullmatch(value) is not None


def _positive(value):
    return type(value) is int and 0 < value <= _MAX_INT


def _dumps(value):
    return json.dumps(value, ensure_ascii=True, separators=(",", ":"))


def _loads(text):
    if not text:
        return {}
    try:
        value = json.loads(text)
    except (TypeError, ValueError):
        return {}
    return value if type(value) is dict else {}


def _link(row):
    if row is None:
        return None
    keys = _LINK_COLS.replace(" ", "").split(",")
    return dict(zip(keys, row))


def _event_ref(provider, ref):
    _need(type(ref) is dict, "invalid")
    if provider == "github":
        repo_id = ref.get("repo_id")
        issue_id = ref.get("issue_id")
        _need(_positive(repo_id) and _positive(issue_id), "invalid")
        return {"repo_id": repo_id, "issue_id": issue_id}
    workspace_id = ref.get("workspace_id")
    team_id = ref.get("team_id")
    issue_id = ref.get("issue_id")
    _need(_id(workspace_id) and _id(team_id) and _id(issue_id), "invalid")
    return {
        "workspace_id": workspace_id,
        "team_id": team_id,
        "issue_id": issue_id,
    }


class Mirror:
    """Durable GitHub and Linear issue-state mirror to one linked job.

    Contract:
    - The host supplies an already private sqlite3.Connection. This class does
      not open files, use a clock, access the network, or store secrets.
    - verify_event(provider, headers, raw, tenant, project) is the trusted
      host callback. It must authenticate and scope the event and return a
      dict with delivery_id, version, state, and provider ref. The ref is
      {repo_id, issue_id} for github and {workspace_id, team_id, issue_id}
      for linear. If tenant, project, or provider is present in the event,
      it must match the host-bound arguments.
    - authorize_link(proposal) is the explicit owner authorization callback.
      It must return True. The first immutable linkage stores both exact
      provider references, one job, and the canonical side.
    - update_job(request) is the host-approved canonical update callback.
      It returns a new integer job revision greater than expected_revision.
      It is called once per canonical version/state tuple. Unknown results
      are durably recorded and are never blindly retried.
    - reconcile_update(intent) explicitly resolves an uncertain intent. It
      returns {applied: bool, revision: int} with revision required when
      applied is True.
    - The noncanonical provider is a read-only mirror. Its state events can
      bind to the existing link and record a matching mirror observation, but
      can never update the job or roll back canonical state.
    - reconcile(idempotency_key) is explicit reconciliation for an unknown
      callback result.

    Limits:
    - Events must arrive after the immutable link exists.
    - Issue removal, unlinking, provider writes, provider refetching, and
      automatic retry are not implemented.
    - Session/state ordering uses the host-supplied positive version. A
      newer canonical version is blocked while an unresolved intent exists.
    - Divergent same-version canonical state and divergent read-only mirror
      state are rejected as conflicts.
    """

    def __init__(self, db, *, verify_event, authorize_link, update_job,
                 reconcile_update):
        _need(isinstance(db, sqlite3.Connection), "invalid")
        _need(callable(verify_event), "denied")
        _need(callable(authorize_link), "denied")
        _need(callable(update_job), "denied")
        _need(callable(reconcile_update), "denied")
        self.db = db
        self.verify_event = verify_event
        self.authorize_link = authorize_link
        self.update_job = update_job
        self.reconcile_update = reconcile_update
        db.isolation_level = None
        db.execute(
            "CREATE TABLE IF NOT EXISTS mirror_links ("
            "link_id TEXT PRIMARY KEY, tenant TEXT NOT NULL,"
            "project TEXT NOT NULL, job_id TEXT NOT NULL,"
            "github_repo_id INTEGER NOT NULL,"
            "github_issue_id INTEGER NOT NULL,"
            "linear_workspace_id TEXT NOT NULL,"
            "linear_team_id TEXT NOT NULL,"
            "linear_issue_id TEXT NOT NULL,"
            "canonical TEXT NOT NULL CHECK(canonical IN ('github','linear')),"
            "github_version INTEGER NOT NULL DEFAULT 0,"
            "github_state TEXT NOT NULL DEFAULT '',"
            "linear_version INTEGER NOT NULL DEFAULT 0,"
            "linear_state TEXT NOT NULL DEFAULT '',"
            "canonical_version INTEGER NOT NULL DEFAULT 0,"
            "canonical_state TEXT NOT NULL DEFAULT '',"
            "job_revision INTEGER NOT NULL DEFAULT 0,"
            "UNIQUE (tenant, project, job_id),"
            "UNIQUE (tenant, project, github_repo_id, github_issue_id),"
            "UNIQUE (tenant, project, linear_workspace_id,"
            " linear_team_id, linear_issue_id))"
        )
        db.execute(
            "CREATE TABLE IF NOT EXISTS mirror_deliveries ("
            "tenant TEXT NOT NULL, project TEXT NOT NULL,"
            "provider TEXT NOT NULL, delivery_id TEXT NOT NULL,"
            "link_id TEXT NOT NULL, idem_key TEXT,"
            "status TEXT NOT NULL, result TEXT NOT NULL,"
            "PRIMARY KEY (tenant, project, provider, delivery_id))"
        )
        db.execute(
            "CREATE TABLE IF NOT EXISTS mirror_intents ("
            "idem_key TEXT PRIMARY KEY, tenant TEXT NOT NULL,"
            "project TEXT NOT NULL, link_id TEXT NOT NULL,"
            "canonical TEXT NOT NULL, version INTEGER NOT NULL,"
            "state TEXT NOT NULL, base_version INTEGER NOT NULL,"
            "expected_revision INTEGER NOT NULL,"
            "new_revision INTEGER, status TEXT NOT NULL,"
            "result TEXT NOT NULL)"
        )

    def _link_by_ref(self, tenant, project, provider, ref):
        if provider == "github":
            return _link(self.db.execute(
                "SELECT " + _LINK_COLS + " FROM mirror_links "
                "WHERE tenant=? AND project=? AND github_repo_id=? "
                "AND github_issue_id=?",
                (tenant, project, ref["repo_id"], ref["issue_id"]),
            ).fetchone())
        return _link(self.db.execute(
            "SELECT " + _LINK_COLS + " FROM mirror_links "
            "WHERE tenant=? AND project=? AND linear_workspace_id=? "
            "AND linear_team_id=? AND linear_issue_id=?",
            (tenant, project, ref["workspace_id"], ref["team_id"],
             ref["issue_id"]),
        ).fetchone())

    def _delivery_seen(self, tenant, project, provider, delivery_id):
        row = self.db.execute(
            "SELECT status, result FROM mirror_deliveries "
            "WHERE tenant=? AND project=? AND provider=? AND delivery_id=?",
            (tenant, project, provider, delivery_id),
        ).fetchone()
        if row is None:
            return None
        result = _loads(row[1])
        if not result:
            result = {"status": "uncertain"}
        return result

    def _authorize(self, proposal):
        try:
            ok = self.authorize_link(dict(proposal))
        except MirrorError:
            raise
        except Exception:
            raise MirrorError("denied") from None
        _need(ok is True, "denied")

    def link(self, tenant, project, job_id, canonical=None, github=None,
             linear=None, **kwargs):
        if type(canonical) is dict and type(github) is dict:
            github, linear, canonical = canonical, github, linear
        if github is None:
            github = {
                "repo_id": kwargs.get("github_repo_id"),
                "issue_id": kwargs.get("github_issue_id"),
            }
        if linear is None:
            linear = {
                "workspace_id": kwargs.get("linear_workspace_id"),
                "team_id": kwargs.get("linear_team_id"),
                "issue_id": kwargs.get("linear_issue_id"),
            }
        _need(_id(tenant) and _id(project) and _id(job_id), "invalid")
        _need(canonical in ("github", "linear"), "invalid")
        gh = _event_ref("github", github)
        ln = _event_ref("linear", linear)
        raw = "\0".join((
            tenant, project, job_id,
            str(gh["repo_id"]), str(gh["issue_id"]),
            ln["workspace_id"], ln["team_id"], ln["issue_id"],
            canonical,
        )).encode("utf-8")
        link_id = "lk:" + hashlib.sha256(raw).hexdigest()[:32]
        proposal = {
            "link_id": link_id,
            "tenant": tenant,
            "project": project,
            "job_id": job_id,
            "github": dict(gh),
            "linear": dict(ln),
            "canonical": canonical,
        }
        self._authorize(proposal)
        db = self.db
        db.execute("BEGIN IMMEDIATE")
        try:
            taken = db.execute(
                "SELECT 1 FROM mirror_links WHERE "
                "(tenant=? AND project=? AND job_id=?) OR "
                "(tenant=? AND project=? AND github_repo_id=? "
                "AND github_issue_id=?) OR "
                "(tenant=? AND project=? AND linear_workspace_id=? "
                "AND linear_team_id=? AND linear_issue_id=?)",
                (tenant, project, job_id,
                 tenant, project, gh["repo_id"], gh["issue_id"],
                 tenant, project, ln["workspace_id"], ln["team_id"],
                 ln["issue_id"]),
            ).fetchone()
            _need(taken is None, "conflict")
            db.execute(
                "INSERT INTO mirror_links(link_id, tenant, project, job_id,"
                " github_repo_id, github_issue_id, linear_workspace_id,"
                " linear_team_id, linear_issue_id, canonical) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (link_id, tenant, project, job_id, gh["repo_id"],
                 gh["issue_id"], ln["workspace_id"], ln["team_id"],
                 ln["issue_id"], canonical),
            )
            db.execute("COMMIT")
        except sqlite3.IntegrityError:
            db.execute("ROLLBACK")
            raise MirrorError("conflict") from None
        except Exception:
            db.execute("ROLLBACK")
            raise
        return dict(proposal)

    def _verified_event(self, provider, headers, raw, tenant, project):
        _need(provider in ("github", "linear"), "invalid")
        _need(_id(tenant) and _id(project), "scope")
        try:
            event = self.verify_event(provider, headers, raw, tenant, project)
        except MirrorError:
            raise
        except Exception:
            raise MirrorError("denied") from None
        _need(type(event) is dict, "denied")
        if "tenant" in event:
            _need(event["tenant"] == tenant, "scope")
        if "project" in event:
            _need(event["project"] == project, "scope")
        if "provider" in event:
            _need(event["provider"] == provider, "scope")
        delivery_id = event.get("delivery_id")
        version = event.get("version")
        state = event.get("state")
        _need(_id(delivery_id) and _positive(version) and _id(state),
              "invalid")
        ref = _event_ref(provider, event.get("ref"))
        return {
            "delivery_id": delivery_id,
            "version": version,
            "state": state,
            "ref": ref,
        }

    def _idem(self, tenant, project, link_id, provider, version, state):
        raw = "\0".join((
            tenant, project, link_id, provider, str(version), state,
        )).encode("utf-8")
        return "idm:" + hashlib.sha256(raw).hexdigest()[:32]

    def _provider_version_state(self, link, provider):
        if provider == "github":
            return link["github_version"], link["github_state"]
        return link["linear_version"], link["linear_state"]

    def _set_provider_state(self, link_id, provider, version, state):
        if provider == "github":
            return self.db.execute(
                "UPDATE mirror_links SET github_version=?, github_state=? "
                "WHERE link_id=?",
                (version, state, link_id),
            )
        return self.db.execute(
            "UPDATE mirror_links SET linear_version=?, linear_state=? "
            "WHERE link_id=?",
            (version, state, link_id),
        )

    def _reserve_canonical(self, link, event, idem_key):
        db = self.db
        db.execute("BEGIN IMMEDIATE")
        try:
            row = db.execute(
                "SELECT status, result FROM mirror_deliveries "
                "WHERE tenant=? AND project=? AND provider=? "
                "AND delivery_id=?",
                (link["tenant"], link["project"], link["canonical"],
                 event["delivery_id"]),
            ).fetchone()
            if row is not None:
                db.execute("COMMIT")
                result = _loads(row[1]) or {"status": "uncertain"}
                return "seen", result
            existing = db.execute(
                "SELECT status, result FROM mirror_intents WHERE idem_key=?",
                (idem_key,),
            ).fetchone()
            if existing is not None:
                db.execute("COMMIT")
                result = _loads(existing[1])
                if not result:
                    status = "uncertain" if existing[0] in (
                        "intent", "uncertain") else existing[0]
                    result = {"status": status, "idempotency_key": idem_key}
                return "seen", result
            pending = db.execute(
                "SELECT idem_key FROM mirror_intents "
                "WHERE link_id=? AND status IN ('intent','uncertain') "
                "LIMIT 1",
                (link["link_id"],),
            ).fetchone()
            if pending is not None:
                db.execute("COMMIT")
                return "blocked", {
                    "status": "uncertain",
                    "idempotency_key": pending[0],
                    "reason": "pending_intent",
                }
            cur = db.execute(
                "SELECT canonical_version, canonical_state, job_revision "
                "FROM mirror_links WHERE link_id=?",
                (link["link_id"],),
            ).fetchone()
            _need(cur is not None, "unknown")
            current_version, current_state, revision = cur
            if event["version"] < current_version:
                result = {"status": "stale", "version": current_version}
                db.execute(
                    "INSERT INTO mirror_deliveries VALUES (?, ?, ?, ?, ?, ?,"
                    " 'complete', ?)",
                    (link["tenant"], link["project"], link["canonical"],
                     event["delivery_id"], link["link_id"], None,
                     _dumps(result)),
                )
                db.execute("COMMIT")
                return "seen", result
            if event["version"] == current_version:
                _need(event["state"] == current_state, "conflict")
                result = {"status": "duplicate", "version": current_version,
                          "state": current_state}
                db.execute(
                    "INSERT INTO mirror_deliveries VALUES (?, ?, ?, ?, ?, ?,"
                    " 'complete', ?)",
                    (link["tenant"], link["project"], link["canonical"],
                     event["delivery_id"], link["link_id"], None,
                     _dumps(result)),
                )
                db.execute("COMMIT")
                return "seen", result
            _need(event["version"] > current_version, "conflict")
            db.execute(
                "INSERT INTO mirror_intents(idem_key, tenant, project,"
                " link_id, canonical, version, state, base_version,"
                " expected_revision, status, result) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'intent', ?)",
                (idem_key, link["tenant"], link["project"], link["link_id"],
                 link["canonical"], event["version"], event["state"],
                 current_version, revision, "{}"),
            )
            db.execute(
                "INSERT INTO mirror_deliveries VALUES (?, ?, ?, ?, ?, ?,"
                " 'processing', ?)",
                (link["tenant"], link["project"], link["canonical"],
                 event["delivery_id"], link["link_id"], idem_key,
                 _dumps({"status": "uncertain", "idempotency_key": idem_key,
                         "reason": "processing"})),
            )
            db.execute("COMMIT")
            return "reserved", {
                "base_version": current_version,
                "expected_revision": revision,
            }
        except Exception:
            db.execute("ROLLBACK")
            raise

    def _finish_intent(self, idem_key, status, result, new_revision=None):
        db = self.db
        db.execute("BEGIN IMMEDIATE")
        try:
            db.execute(
                "UPDATE mirror_intents SET status=?, result=?,"
                " new_revision=COALESCE(?, new_revision) WHERE idem_key=?",
                (status, _dumps(result), new_revision, idem_key),
            )
            db.execute(
                "UPDATE mirror_deliveries SET status=?, result=? "
                "WHERE idem_key=?",
                ("complete" if status in ("applied", "failed")
                 else "uncertain", _dumps(result), idem_key),
            )
            db.execute("COMMIT")
        except Exception:
            db.execute("ROLLBACK")
            raise

    def _handle_read_only(self, link, provider, event):
        db = self.db
        db.execute("BEGIN IMMEDIATE")
        try:
            row = db.execute(
                "SELECT status, result FROM mirror_deliveries "
                "WHERE tenant=? AND project=? AND provider=? "
                "AND delivery_id=?",
                (link["tenant"], link["project"], provider,
                 event["delivery_id"]),
            ).fetchone()
            if row is not None:
                db.execute("COMMIT")
                return _loads(row[1]) or {"status": "uncertain"}
            version, state = self._provider_version_state(link, provider)
            current = db.execute(
                "SELECT canonical_version, canonical_state FROM mirror_links "
                "WHERE link_id=?",
                (link["link_id"],),
            ).fetchone()
            _need(current is not None, "unknown")
            canonical_version, canonical_state = current
            if event["version"] < version:
                result = {"status": "stale", "version": version}
            elif event["version"] == version:
                _need(event["state"] == state, "conflict")
                result = {"status": "duplicate", "version": version,
                          "state": state}
            else:
                if canonical_version == 0:
                    result = {"status": "read_only"}
                else:
                    _need(event["state"] == canonical_state, "conflict")
                    self._set_provider_state(
                        link["link_id"], provider, event["version"],
                        event["state"],
                    )
                    result = {"status": "mirrored",
                              "version": event["version"],
                              "state": event["state"]}
            db.execute(
                "INSERT INTO mirror_deliveries VALUES (?, ?, ?, ?, ?, ?,"
                " 'complete', ?)",
                (link["tenant"], link["project"], provider,
                 event["delivery_id"], link["link_id"], None,
                 _dumps(result)),
            )
            db.execute("COMMIT")
            return result
        except Exception:
            db.execute("ROLLBACK")
            raise

    def _update_request(self, link, event, idem_key, expected_revision):
        if link["canonical"] == "github":
            ref = {
                "repo_id": link["github_repo_id"],
                "issue_id": link["github_issue_id"],
            }
        else:
            ref = {
                "workspace_id": link["linear_workspace_id"],
                "team_id": link["linear_team_id"],
                "issue_id": link["linear_issue_id"],
            }
        return {
            "tenant": link["tenant"],
            "project": link["project"],
            "link_id": link["link_id"],
            "job_id": link["job_id"],
            "canonical": link["canonical"],
            "ref": ref,
            "version": event["version"],
            "state": event["state"],
            "expected_revision": expected_revision,
            "idempotency_key": idem_key,
        }

    def handle_event(self, provider, headers, raw, tenant, project):
        _need(provider in ("github", "linear"), "invalid")
        _need(_id(tenant) and _id(project), "scope")
        event = self._verified_event(
            provider, headers, raw, tenant, project
        )
        link = self._link_by_ref(
            tenant, project, provider, event["ref"]
        )
        _need(link is not None, "unmapped")
        seen = self._delivery_seen(
            tenant, project, provider, event["delivery_id"]
        )
        if seen is not None:
            return seen
        if provider != link["canonical"]:
            return self._handle_read_only(link, provider, event)
        idem_key = self._idem(
            tenant, project, link["link_id"], provider,
            event["version"], event["state"],
        )
        state, detail = self._reserve_canonical(link, event, idem_key)
        if state == "seen":
            return detail
        if state == "blocked":
            return detail
        request = self._update_request(
            link, event, idem_key, detail["expected_revision"]
        )
        try:
            revision = self.update_job(dict(request))
        except Exception:
            result = {"status": "uncertain",
                      "idempotency_key": idem_key}
            self._finish_intent(idem_key, "uncertain", result)
            return result
        if (type(revision) is not int
                or revision <= detail["expected_revision"]
                or revision > _MAX_INT):
            result = {"status": "uncertain",
                      "idempotency_key": idem_key}
            self._finish_intent(idem_key, "uncertain", result)
            return result
        result = {
            "status": "applied",
            "link_id": link["link_id"],
            "job_id": link["job_id"],
            "idempotency_key": idem_key,
            "version": event["version"],
            "state": event["state"],
            "job_revision": revision,
        }
        db = self.db
        db.execute("BEGIN IMMEDIATE")
        try:
            cur = db.execute(
                "SELECT canonical_version FROM mirror_links WHERE link_id=?",
                (link["link_id"],),
            ).fetchone()
            _need(cur is not None and cur[0] == detail["base_version"],
                  "conflict")
            cur = db.execute(
                "UPDATE mirror_links SET canonical_version=?,"
                " canonical_state=?, "
                + ("github_version=?, github_state=?, "
                   if provider == "github" else
                   "linear_version=?, linear_state=?, ")
                + "job_revision=? WHERE link_id=?"
                " AND canonical_version=?",
                (event["version"], event["state"], event["version"],
                 event["state"], revision, link["link_id"],
                 detail["base_version"]),
            )
            _need(cur.rowcount == 1, "conflict")
            db.execute(
                "UPDATE mirror_intents SET status='applied', result=?,"
                " new_revision=? WHERE idem_key=?",
                (_dumps(result), revision, idem_key),
            )
            db.execute(
                "UPDATE mirror_deliveries SET status='complete', result=? "
                "WHERE idem_key=?",
                (_dumps(result), idem_key),
            )
            db.execute("COMMIT")
        except Exception:
            db.execute("ROLLBACK")
            self._finish_intent(idem_key, "uncertain", {
                "status": "uncertain", "idempotency_key": idem_key,
            })
            return {"status": "uncertain", "idempotency_key": idem_key}
        return result

    def reconcile(self, idempotency_key):
        _need(_id(idempotency_key), "invalid")
        row = self.db.execute(
            "SELECT tenant, project, link_id, canonical, version, state,"
            " base_version, expected_revision, status, result"
            " FROM mirror_intents WHERE idem_key=?",
            (idempotency_key,),
        ).fetchone()
        _need(row is not None, "unknown")
        (tenant, project, link_id, canonical, version, state, base_version,
         expected_revision, status, stored) = row
        if status in ("applied", "failed"):
            result = _loads(stored)
            if not result:
                result = {"status": status, "idempotency_key": idempotency_key}
            return result
        link = _link(self.db.execute(
            "SELECT " + _LINK_COLS + " FROM mirror_links WHERE link_id=?",
            (link_id,),
        ).fetchone())
        _need(link is not None, "unknown")
        if canonical == "github":
            ref = {
                "repo_id": link["github_repo_id"],
                "issue_id": link["github_issue_id"],
            }
        else:
            ref = {
                "workspace_id": link["linear_workspace_id"],
                "team_id": link["linear_team_id"],
                "issue_id": link["linear_issue_id"],
            }
        intent = {
            "tenant": tenant,
            "project": project,
            "link_id": link_id,
            "job_id": link["job_id"],
            "canonical": canonical,
            "ref": ref,
            "version": version,
            "state": state,
            "expected_revision": expected_revision,
            "idempotency_key": idempotency_key,
        }
        try:
            answer = self.reconcile_update(dict(intent))
        except Exception:
            result = {"status": "uncertain",
                      "idempotency_key": idempotency_key}
            self._finish_intent(idempotency_key, "uncertain", result)
            return result
        _need(type(answer) is dict, "uncertain")
        applied = answer.get("applied")
        _need(type(applied) is bool, "uncertain")
        if not applied:
            result = {"status": "failed", "reason": "not_applied",
                      "idempotency_key": idempotency_key}
            self._finish_intent(idempotency_key, "failed", result)
            return result
        revision = answer.get("revision")
        _need(_positive(revision) and revision > expected_revision,
              "uncertain")
        db = self.db
        db.execute("BEGIN IMMEDIATE")
        try:
            cur = db.execute(
                "SELECT canonical_version FROM mirror_links WHERE link_id=?",
                (link_id,),
            ).fetchone()
            _need(cur is not None, "unknown")
            if cur[0] != base_version:
                result = {"status": "failed", "reason": "stale",
                          "idempotency_key": idempotency_key}
                db.execute(
                    "UPDATE mirror_intents SET status='failed', result=? "
                    "WHERE idem_key=?",
                    (_dumps(result), idempotency_key),
                )
                db.execute(
                    "UPDATE mirror_deliveries SET status='complete', result=? "
                    "WHERE idem_key=?",
                    (_dumps(result), idempotency_key),
                )
                db.execute("COMMIT")
                return result
            result = {
                "status": "applied",
                "link_id": link_id,
                "job_id": link["job_id"],
                "idempotency_key": idempotency_key,
                "version": version,
                "state": state,
                "job_revision": revision,
            }
            cur = db.execute(
                "UPDATE mirror_links SET canonical_version=?,"
                " canonical_state=?, "
                + ("github_version=?, github_state=?, "
                   if canonical == "github" else
                   "linear_version=?, linear_state=?, ")
                + "job_revision=? WHERE link_id=? AND canonical_version=?",
                (version, state, version, state, revision, link_id,
                 base_version),
            )
            _need(cur.rowcount == 1, "conflict")
            db.execute(
                "UPDATE mirror_intents SET status='applied', result=?,"
                " new_revision=? WHERE idem_key=?",
                (_dumps(result), revision, idempotency_key),
            )
            db.execute(
                "UPDATE mirror_deliveries SET status='complete', result=? "
                "WHERE idem_key=?",
                (_dumps(result), idempotency_key),
            )
            db.execute("COMMIT")
        except Exception:
            db.execute("ROLLBACK")
            result = {"status": "uncertain",
                      "idempotency_key": idempotency_key}
            self._finish_intent(idempotency_key, "uncertain", result)
            return result
        return result


IssueMirror = Mirror
