"""Host requirements for ExecutionService.

bind(tenant, project, journal_path) must return (runner, resolve_job,
resolve_answer). runner._sched must be a Scheduler over that exact journal path
and project. resolve_job authorizes the create record and returns its job.
resolve_answer authorizes an answer against the trusted coordinator. Runner
and Scheduler callbacks must enforce ongoing authorization.
"""

import hashlib
import time

from . import protocol, team
from .dispatch import dispatch_pending
from .scheduler import Scheduler
from .service import Service
from .team import Denied


class ExecutionService(Service):
    def __init__(self, *args, bind, **kwargs):
        if not callable(bind):
            raise ValueError("bind must be callable")
        super().__init__(*args, **kwargs)
        self._bind = bind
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
        self._coordinator(credential, tenant, project)
        self._resolve(tenant, project)
        runner, resolve_job, resolve_answer, sched = self._binding(
            tenant, project
        )
        with self._coordinator_lock(tenant, project):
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
                    done = dispatch_pending(
                        self._api, credential, tenant, project, runner,
                        self._coordinator, resolve_answer, limit=1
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
                        sched, resolve_job
                    )
                elif action in ("pause", "cancel", "resume"):
                    self._require_no_lease(sched, record["object_id"])
                    self._apply_command(tenant, project, record, receipt)
                    self._api.acknowledge(
                        credential, tenant, project, receipt
                    )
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

    def _require_no_lease(self, sched, job_id):
        latest = sched._latest(job_id)
        if isinstance(latest, dict):
            records = latest.get("records")
            if isinstance(records, dict) and records.get("attempt") is not None:
                raise protocol.ProtocolError("conflict")

    def _process_create(self, credential, tenant, project, record, receipt,
                        sched, resolve_job):
        if record.get("expected_revision") != 0:
            raise protocol.ProtocolError("conflict")
        job = protocol.validate(
            resolve_job(tenant, project, record, receipt), "job"
        )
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
        runner, _resolve_job, _resolve_answer, sched = self._binding(
            tenant, project
        )
        with self._coordinator_lock(tenant, project):
            if self._api.pending(credential, tenant, project, 1):
                raise protocol.ProtocolError("conflict")
            latest = sched._latest(job_id)
            event = latest.get("event") if isinstance(latest, dict) else None
            if not isinstance(event, dict) or event.get("state") != "queued":
                raise protocol.ProtocolError("conflict")
            if sched._job_record(job_id, latest) is None:
                raise protocol.ProtocolError("invalid")
            creator = None
            for projection in sched._stream(job_id):
                stored = (projection.get("event")
                          if isinstance(projection, dict) else None)
                if (isinstance(stored, dict)
                        and stored.get("type") == "job.accepted"):
                    creator = stored.get("actor")
                    break
            if not protocol._id(creator):
                raise protocol.ProtocolError("invalid")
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
            if type(revision) is not int or revision != event.get("job_revision"):
                raise protocol.ProtocolError("conflict")
            try:
                return runner.run_attempt(**kwargs)
            finally:
                self._sync_queue(tenant, project, runner, job_id)
