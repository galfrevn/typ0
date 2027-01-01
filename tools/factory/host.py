"""Host requirements for ExecutionService.

bind(tenant, project, journal_path) must return (runner, resolve_job,
resolve_answer). runner._sched must be a Scheduler over that exact journal path
and project. resolve_job authorizes the create record and returns its job.
resolve_answer authorizes an answer against the trusted coordinator. Runner
and Scheduler callbacks must enforce ongoing authorization.
confirm_retired(tenant, project, attempt) must be idempotent, read-only, and
return True only when the attempt is retired.
"""

import hashlib
import time

from . import protocol, team
from .scheduler import Scheduler
from .service import Service
from .team import Denied


class ExecutionService(Service):
    def __init__(self, *args, bind, confirm_retired=None, **kwargs):
        if not callable(bind):
            raise ValueError("bind must be callable")
        if confirm_retired is not None and not callable(confirm_retired):
            raise ValueError("confirm_retired must be callable")
        super().__init__(*args, **kwargs)
        self._bind = bind
        self._confirm_retired = confirm_retired
        self._bound = {}

    def _binding(self, tenant, project):
        key = (tenant, project)
        found = self._bound.get(key)
        if found is not None:
            return found
        self._resolve(tenant, project)
        path = self._project_dir(tenant, project) / "journal.sqlite"
        values = self._bind(tenant, project, path)
        if not isinstance(values, tuple) or len(values) != 3:
            raise ValueError("invalid binding")
        runner, resolve_job, resolve_answer = values
        if not callable(resolve_job) or not callable(resolve_answer):
            raise ValueError("invalid binding")
        try:
            sched = runner._sched
        except AttributeError:
            raise ValueError("invalid runner") from None
        if not isinstance(sched, Scheduler):
            raise ValueError("invalid runner scheduler")
        if (sched.journal.path != path
                or sched.journal.project_id != project):
            raise ValueError("journal mismatch")
        found = (runner, resolve_job, resolve_answer, sched)
        self._bound[key] = found
        return found

    def request(self, credential, tenant, project, line):
        actor, role = self._api._authenticate_request(
            credential, tenant, project
        )
        record = protocol.decode(line, "control")
        if record["project_id"] != project or record["actor"] != actor:
            raise Denied("denied")
        if record["action"] != "answer":
            return super().request(credential, tenant, project, line)
        actions = team._ROLE_ACTIONS.get(role)
        if actions is None or "answer" not in actions:
            raise Denied("denied")
        self._resolve(tenant, project)
        with self._coordinator_lock(tenant, project):
            return self._api.request(
                credential, tenant, project, line, check_answer=True
            )

    def process(self, credential, tenant, project, limit=64):
        if (type(limit) is not int or limit < 1
                or limit > team._MAX_PENDING):
            raise protocol.ProtocolError("limit")
        coordinator = self._coordinator(credential, tenant, project)
        self._resolve(tenant, project)
        with self._coordinator_lock(tenant, project):
            runner, resolve_job, resolve_answer, sched = self._binding(
                tenant, project
            )

            def guarded_resolve_answer(record, receipt_id, coordinator_arg):
                plan = resolve_answer(
                    dict(record), receipt_id, coordinator_arg
                )
                if self._coordinator(
                        credential, tenant, project) != coordinator:
                    raise Denied("denied")
                if not self._authorize_actor(
                        tenant, project, record["actor"], "answer"):
                    raise Denied("denied")
                return plan

            processed = []
            for _ in range(limit):
                batch = self._api.pending(credential, tenant, project, 1)
                if not batch:
                    break
                if len(batch) != 1 or not isinstance(batch[0], dict):
                    raise protocol.ProtocolError("invalid")
                item = batch[0]
                receipt = item.get("receipt_id")
                record = item.get("record")
                if not (type(receipt) is str and protocol._id(receipt)
                        and isinstance(record, dict)):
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
                if not self._authorize_actor(
                        tenant, project, record["actor"], action):
                    raise Denied("denied")
                if action == "answer":
                    from .dispatch import dispatch_pending
                    done = dispatch_pending(
                        self._api, credential, tenant, project, runner,
                        self._coordinator, guarded_resolve_answer, limit=1
                    )
                    if done != [receipt]:
                        raise protocol.ProtocolError("invalid")
                    processed.extend(done)
                    self._sync_queue(
                        tenant, project, runner, record["object_id"]
                    )
                    continue
                if action == "create":
                    self._process_create(
                        credential, tenant, project, record, receipt,
                        sched, resolve_job, coordinator
                    )
                elif action in ("pause", "cancel", "resume"):
                    waiting = self._require_no_lease(
                        sched, runner, record["object_id"], action, receipt
                    )
                    self._apply_command(tenant, project, record, receipt)
                    evicted = False
                    if waiting is not None:
                        evicted = self._evict_waiting_binding(
                            tenant, project, record["object_id"],
                            waiting[0], waiting[1],
                        )
                    self._api.acknowledge(
                        credential, tenant, project, receipt
                    )
                    if evicted:
                        processed.append(receipt)
                        break
                else:
                    raise protocol.ProtocolError("unsupported")
                processed.append(receipt)
            return processed

    def _coordinator(self, credential, tenant, project):
        actor, role = self._api._authenticate_request(
            credential, tenant, project
        )
        if role != "coordinator":
            raise Denied("denied")
        return actor

    def _recovery_scope(self, attempt, job, event, project, job_id,
                        attempt_id=None, generation=None):
        job = protocol.validate(job, "job")
        attempt = protocol.validate(attempt, "attempt")
        event = protocol.validate(event)
        protocol._require(
            (job["project_id"], job["job_id"]) == (project, job_id)
            and (attempt["project_id"], attempt["job_id"]) == (project, job_id)
            and job["job_revision"] == attempt["job_revision"]
            and (event["project_id"], event["stream_kind"], event["stream_id"], event.get("job_id")) == (project, "job", job_id, job_id)
            and (attempt_id is None or attempt["attempt_id"] == attempt_id) and (generation is None or attempt["generation"] == generation), "conflict",
        )
        if attempt_id is not None:
            protocol._require(event["job_revision"] == job["job_revision"]
                               and event.get("attempt_id") == attempt_id, "conflict")
        event_id = "evt_" + hashlib.sha256(
            (project + "\0" + job_id + "\0" + attempt["attempt_id"]
             + "\0" + str(attempt["generation"])).encode("utf-8")
        ).hexdigest()[:40]
        return attempt, job, event, event_id

    def _recovery_event(self, attempt, job, actor, seq, event_id, exhausted):
        protocol._require(protocol._id(actor) and protocol._positive(seq), "invalid")
        if exhausted:
            event_type, state, reason = "job.closed", "failed", "attempt_limit"
        else:
            event_type, state, reason = "job.retried", "queued", "lease_expired"
        event = {
            "v": 1, "project_id": job["project_id"], "event_id": event_id,
            "stream_kind": "job", "stream_id": job["job_id"],
            "job_id": job["job_id"], "seq": seq,
            "job_revision": attempt["job_revision"], "attempt_id": attempt["attempt_id"],
            "actor": actor, "type": event_type, "at": attempt["expires_at"],
            "state": state, "reason": reason,
            "payload_ref": attempt["attempt_id"],
        }
        return protocol.validate(event)

    def _require_no_lease(self, sched, runner, job_id, action=None, receipt=None):
        latest = sched._latest(job_id)
        if not isinstance(latest, dict):
            return
        records = latest.get("records")
        attempt = records.get("attempt") if isinstance(records, dict) else None
        if attempt is None:
            return
        event = latest.get("event")
        protocol._require(isinstance(attempt, dict) and isinstance(event, dict)
                           and action in ("pause", "resume", "cancel"), "conflict")
        job = sched._job_record(job_id, latest)
        project = sched.journal.project_id
        protocol._require(isinstance(job, dict) and protocol._id(project)
                           and protocol._id(job_id), "conflict")
        attempt, job, event, event_id = self._recovery_scope(
            attempt, job, event, project, job_id
        )
        if action == "cancel":
            ref = attempt.get("reservation_ref")
            if ((event.get("type"), event.get("state")) in (
                    ("decision.required", "waiting_input"),
                    ("decision.recorded", "queued"))
                    and event.get("attempt_id") == attempt["attempt_id"]
                    and event.get("job_revision") == attempt.get("job_revision")
                    and attempt.get("phase") == "preflight"
                    and attempt.get("owner") == sched.owner
                    and attempt.get("epoch") == sched.epoch
                    and not sched._has_pending_permit(attempt)
                    and protocol._id(ref)
                    and runner._reservation_outstanding(ref) is False):
                return (attempt["attempt_id"], event["job_revision"])
            if (type(receipt) is str and protocol._id(receipt)
                    and event.get("type") == "job.closed"
                    and event.get("state") == "cancelled"
                    and "attempt_id" not in event
                    and event.get("payload_ref") == receipt
                    and event.get("job_revision") == attempt.get("job_revision")
                    and event.get("job_revision") == job.get("job_revision")):
                return (attempt["attempt_id"], event["job_revision"])
        latest_seq = event["seq"]
        try:
            projection = sched._event_projection(job_id, event_id)
            stored = protocol.validate(
                projection.get("event") if isinstance(projection, dict) else None
            )
            protocol._require(stored["seq"] <= latest_seq, "conflict")
            # Keep legacy retry event for cancellation ack replay.
            expected = self._recovery_event(
                attempt, job, stored.get("actor"), stored["seq"], event_id,
                False,
            )
        except Exception:
            raise protocol.ProtocolError("conflict") from None
        protocol._require(stored == expected, "conflict")
        if event["type"] == "job.retried":
            protocol._require(event == stored, "conflict")
            return
        protocol._require(
            event["type"] in ("job.paused", "job.resumed", "job.closed")
            and "attempt_id" not in event and event["job_revision"] == attempt["job_revision"]
            and stored["seq"] < latest_seq, "conflict",
        )

    def _evict_waiting_binding(self, tenant, project, job_id,
                               attempt_id, revision):
        key = (tenant, project)
        bound = self._bound.get(key)
        if not (isinstance(bound, tuple) and len(bound) == 4):
            return False
        runner = bound[0]
        pre = getattr(runner, "_pre", None)
        scope = getattr(pre, "_scope", None)
        pending = getattr(pre, "_pending", None)
        answered = getattr(pre, "_answered", None)
        if (
            pre is not None
            and type(scope) is tuple
            and len(scope) == 7
            and scope[0] == project
            and scope[1] == job_id
            and scope[2] == revision
            and getattr(pre, "_active_attempt", None) is None
            and (
                (pending is not None
                 and getattr(pending, "id", None) == attempt_id)
                or (pending is None
                    and isinstance(answered, dict)
                    and attempt_id in answered)
            )
        ):
            self._bound.pop(key, None)
            return True
        return False

    def _process_create(self, credential, tenant, project, record, receipt,
                        sched, resolve_job, coordinator):
        if record.get("expected_revision") != 0:
            raise protocol.ProtocolError("conflict")
        job = resolve_job(tenant, project, dict(record), receipt)
        job = protocol.validate(job, "job")
        if self._coordinator(credential, tenant, project) != coordinator:
            raise Denied("denied")
        if not self._authorize_actor(
                tenant, project, record["actor"], "create"):
            raise Denied("denied")
        origin = job.get("origin")
        base = job.get("base")
        if (job.get("project_id") != project
                or job.get("job_id") != record.get("object_id")
                or job.get("job_revision") != 1
                or job.get("objective") != record.get("objective")
                or not isinstance(origin, dict)
                or not isinstance(base, dict)
                or origin.get("object") != record.get("origin_ref")
                or base.get("selection") != record.get("selection")):
            raise protocol.ProtocolError("invalid")
        job_id = job["job_id"]
        event_id = "evt_" + hashlib.sha256(
            b"factory-command-event\x00" + receipt.encode("utf-8")
        ).hexdigest()[:40]
        stored = None
        for projection in sched._stream(job_id):
            event = (projection.get("event")
                     if isinstance(projection, dict) else None)
            if (isinstance(event, dict)
                    and event.get("event_id") == event_id):
                stored = event
                break
        if stored is None:
            at = int(time.time())
        else:
            at = stored.get("at")
            if type(at) is not int or at <= 0:
                raise protocol.ProtocolError("conflict")
        event = {
            "v": 1,
            "project_id": project,
            "event_id": event_id,
            "stream_kind": "job",
            "stream_id": job_id,
            "job_id": job_id,
            "seq": 1,
            "job_revision": 1,
            "actor": record["actor"],
            "type": "job.accepted",
            "at": at,
            "state": "queued",
            "reason": "admitted",
            "payload_ref": receipt,
        }
        if stored is not None and stored != event:
            raise protocol.ProtocolError("conflict")
        try:
            sched.submit(job, event)
        except ValueError:
            raise protocol.ProtocolError("conflict") from None
        self._apply_command(tenant, project, record, receipt)
        self._api.acknowledge(credential, tenant, project, receipt)


    def recover_attempt(self, credential, tenant, project, job_id, attempt_id, generation):
        protocol._require(protocol._id(job_id) and protocol._id(attempt_id) and protocol._positive(generation), "invalid")
        self._coordinator(credential, tenant, project)
        self._resolve(tenant, project)
        with self._coordinator_lock(tenant, project):
            runner, _, _, sched = self._binding(tenant, project)
            actor = self._coordinator(credential, tenant, project)
            latest = sched._latest(job_id)
            protocol._require(isinstance(latest, dict), "conflict")
            records = latest.get("records")
            attempt = records.get("attempt") if isinstance(records, dict) else None
            event = latest.get("event")
            job = sched._job_record(job_id, latest)
            protocol._require(isinstance(attempt, dict) and isinstance(event, dict) and isinstance(job, dict), "conflict")
            attempt, job, event, event_id = self._recovery_scope(
                attempt, job, event, project, job_id, attempt_id, generation
            )
            exhausted = sched._exhausted(job_id)
            seq = (event["seq"]
                   if event["type"] in ("job.retried", "job.closed")
                   else sched._current_seq(job_id) + 1)
            expected = self._recovery_event(
                attempt, job, actor, seq, event_id, exhausted
            )
            protocol._require(time.time() >= attempt["expires_at"], "conflict")
            if event["type"] in ("job.retried", "job.closed"):
                protocol._require(event == expected, "conflict")
                self._sync_queue(tenant, project, runner, job_id)
                return False
            protocol._require(event["state"] in ("preflight", "running")
                              and attempt["phase"] in ("preflight", "running"), "conflict")
            try:
                protocol._require(callable(self._confirm_retired), "denied")
                confirmed = self._confirm_retired(tenant, project, dict(attempt))
            except Exception:
                raise Denied("denied") from None
            if confirmed is not True:
                raise Denied("denied")
            rechecked = self._coordinator(credential, tenant, project)
            if rechecked != actor:
                raise Denied("denied")
            try:
                committed = runner.expire(event=expected, retired=True)
            except ValueError:
                raise protocol.ProtocolError("conflict") from None
            self._sync_queue(tenant, project, runner, job_id)
            return committed

    def _sync_queue(self, tenant, project, runner, job_id):
        latest = runner._sched._latest(job_id)
        if not isinstance(latest, dict):
            return
        event = latest.get("event")
        if not isinstance(event, dict):
            return
        state = event.get("state")
        revision = event.get("job_revision")
        if type(state) is str and protocol._positive(revision):
            self._queue_upsert(
                tenant, project, job_id, revision, state
            )

    def run_attempt(self, credential, tenant, project, **kwargs):
        job_id = kwargs.get("job_id")
        if not protocol._id(job_id):
            raise protocol.ProtocolError("invalid")
        self._coordinator(credential, tenant, project)
        self._resolve(tenant, project)
        with self._coordinator_lock(tenant, project):
            runner, _resolve_job, _resolve_answer, sched = self._binding(
                tenant, project
            )
            if self._api.pending(credential, tenant, project, 1):
                raise protocol.ProtocolError("conflict")
            latest = sched._latest(job_id)
            event = latest.get("event") if isinstance(latest, dict) else None
            if not isinstance(event, dict) or event.get("state") != "queued":
                raise protocol.ProtocolError("conflict")
            if sched._job_record(job_id, latest) is None:
                raise protocol.ProtocolError("invalid")
            creator = None
            queued_owner = None
            queued_revision = event.get("job_revision")
            for projection in sched._stream(job_id):
                stored = (projection.get("event")
                          if isinstance(projection, dict) else None)
                if (isinstance(stored, dict)
                        and stored.get("type") == "job.accepted"):
                    actor = stored.get("actor")
                    if creator is None:
                        creator = actor
                        if not protocol._id(creator):
                            raise protocol.ProtocolError("invalid")
                    if stored.get("job_revision") == queued_revision:
                        queued_owner = actor
                        break
            if not protocol._id(creator):
                raise protocol.ProtocolError("invalid")
            if (queued_owner is None
                    or not protocol._id(queued_owner)
                    or queued_owner != creator):
                raise protocol.ProtocolError("conflict")
            if not self._authorize_actor(
                    tenant, project, creator, "create"):
                raise Denied("denied")
            lease_event = kwargs.get("lease_event")
            attempt_record = kwargs.get("attempt_record")
            if (not isinstance(lease_event, dict)
                    or not isinstance(attempt_record, dict)):
                raise protocol.ProtocolError("invalid")
            if lease_event.get("actor") != creator:
                raise protocol.ProtocolError("conflict")
            revision = kwargs.get("job_revision")
            if (not protocol._positive(revision)
                    or revision != queued_revision):
                raise protocol.ProtocolError("conflict")
            authority_state = self._authority_state(tenant, project)
            with self._queue_tx(tenant, project) as db:
                self._check_queue_sync(tenant, project, db, authority_state)
                row = db.execute(
                    "SELECT job_revision FROM jobs WHERE job_id=?",
                    (job_id,),
                ).fetchone()
            if row is None or row[0] != revision:
                raise protocol.ProtocolError("conflict")
            try:
                return runner.run_attempt(**kwargs)
            finally:
                self._sync_queue(tenant, project, runner, job_id)
