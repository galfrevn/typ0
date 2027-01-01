import hashlib
import math
import time

from . import protocol
from .isolation import edit_range
from .preflight import Question
from .resources import Account, Resources
from .scheduler import Scheduler
from .trees import build as make_build

_OP_FIELDS = frozenset(
    ("path", "sha256", "offset", "expected", "replacement", "max_bytes")
)


class Runner:
    def __init__(self, scheduler, preflight, budget, event_factory, revoked):
        if not isinstance(scheduler, Scheduler):
            raise TypeError("scheduler")
        if not callable(event_factory) or not callable(revoked):
            raise ValueError("invalid callbacks")

        def safe_revoked():
            try:
                return bool(revoked())
            except Exception:
                return True

        self._sched = scheduler
        self._pre = preflight
        self._budget = budget
        self._factory = event_factory
        self._revoked = safe_revoked
        self._journal = scheduler.journal

    def _decision_recorded(self, job_id, question_id, job_revision):
        for proj in self._sched._stream(job_id):
            ev = proj.get("event") or {}
            if (ev.get("type") == "decision.recorded"
                    and ev.get("attempt_id") == question_id
                    and ev.get("job_id") == job_id
                    and ev.get("job_revision") == job_revision):
                return True
        return False

    def _decision_payload_ref(self, job_id, question_id, job_revision):
        ref = None
        for proj in self._sched._stream(job_id):
            ev = proj.get("event") or {}
            if (ev.get("type") == "decision.recorded"
                    and ev.get("attempt_id") == question_id
                    and ev.get("job_id") == job_id
                    and ev.get("job_revision") == job_revision):
                ref = ev.get("payload_ref")
        return ref

    def _live(self, permit, scope):
        if self._revoked():
            return False
        try:
            return bool(self._pre.check(scope, permit))
        except Exception:
            return None

    def _latest_attempt(self, sid, proj=None):
        if proj is not None:
            rec = proj.get("records", {}).get("attempt")
            if rec is not None:
                return rec
        for item in reversed(self._sched._stream(sid)):
            rec = item.get("records", {}).get("attempt")
            if rec is not None:
                return rec
        return None

    def _lease_for(self, job_id, attempt_id):
        lease = None
        for proj in self._sched._stream(job_id):
            ev = proj.get("event") or {}
            if (ev.get("type") == "attempt.leased"
                    and ev.get("attempt_id") == attempt_id
                    and ev.get("job_id") == job_id):
                lease = ev
        return lease

    def _event(self, event_type, state, attempt_id, *, job_id,
               job_revision, actor):
        event = self._factory(event_type, state, attempt_id)
        protocol.validate(event)
        if (event.get("project_id") != self._journal.project_id
                or event.get("stream_kind") != "job"
                or event.get("stream_id") != job_id
                or event.get("job_id") != job_id
                or event.get("job_revision") != job_revision
                or event.get("attempt_id") != attempt_id
                or event.get("type") != event_type
                or event.get("state") != state
                or event.get("actor") != actor):
            raise ValueError("event scope")
        return event

    def _lease_current(self, job_id, attempt_id, generation, expires_at):
        if time.time() >= expires_at:
            return False
        latest = self._sched._latest(job_id)
        if latest is None:
            return False
        previous = latest.get("event") or {}
        if previous.get("state") not in ("preflight", "running"):
            return False
        attempt = latest.get("records", {}).get("attempt")
        if attempt is None:
            return False
        return (
            attempt.get("attempt_id") == attempt_id
            and attempt.get("generation") == generation
            and attempt.get("owner") == self._sched.owner
            and attempt.get("epoch") == self._sched.epoch
        )

    def _settle(self, rid, receipt_id, wall0, cpu0, snapshot_bytes):
        cpu_ms = math.ceil(max(0.0, (time.process_time() - cpu0) * 1000))
        wall_ms = math.ceil(max(0.0, (time.monotonic() - wall0) * 1000))
        actual = Resources(
            cost_microusd=0,
            cpu_ms=cpu_ms,
            wall_ms=wall_ms,
            memory_bytes=snapshot_bytes,
            disk_bytes=0,
            processes=0,
            workers=1,
        )
        return self._budget.settle(rid, receipt_id, actual, retired=True)

    def _reservation_outstanding(self, rid):
        settled = getattr(self._budget, "settled", None)
        if not callable(settled):
            return True
        try:
            return settled(rid) is not True
        except Exception:
            return True

    def run_attempt(self, *, scope, job_id, job_revision, attempt_id, generation,
                    expires_at, lease_event, attempt_record, base_tree, paths,
                    operation, facts, account, maximum, resource_request_id,
                    receipt_id, head, destination, policy, verifier):
        if not (protocol._id(job_id) and protocol._positive(job_revision)):
            raise ValueError("job identity")
        if not (protocol._id(attempt_id) and protocol._positive(generation)):
            raise ValueError("attempt identity")
        if type(expires_at) is not int or expires_at <= 0:
            raise ValueError("expires_at")
        if not isinstance(base_tree, tuple) or not base_tree:
            raise ValueError("base_tree")
        if not isinstance(paths, frozenset) or not paths:
            raise ValueError("paths")
        if not isinstance(account, Account) or type(maximum) is not Resources:
            raise ValueError("budget identity")
        if maximum.workers <= 0:
            raise ValueError("worker")
        if not protocol._id(resource_request_id) or not protocol._id(receipt_id):
            raise ValueError("resource ids")
        if not isinstance(operation, dict) or set(operation) != _OP_FIELDS:
            raise ValueError("operation shape")
        if not isinstance(facts, dict):
            raise ValueError("facts")
        if not protocol._id(destination):
            raise ValueError("candidate identity")
        if not protocol._id(verifier):
            raise ValueError("candidate identity")

        op_path = operation["path"]
        if not isinstance(op_path, str) or op_path not in paths:
            raise ValueError("operation path not permitted")
        if type(operation["offset"]) is not int or operation["offset"] < 0:
            raise ValueError("offset")
        if type(operation["max_bytes"]) is not int or operation["max_bytes"] <= 0:
            raise ValueError("max_bytes")
        if not isinstance(operation["expected"], bytes):
            raise ValueError("expected")
        if not isinstance(operation["replacement"], bytes):
            raise ValueError("replacement")
        sha = operation["sha256"]
        if not isinstance(sha, str) or len(sha) != 64:
            raise ValueError("sha256")

        try:
            snapshot_bytes = sum(len(data) for _, data in base_tree)
            snapshot_bytes += len(operation["replacement"])
        except Exception:
            raise ValueError("base_tree")
        if snapshot_bytes > maximum.memory_bytes:
            return ("failed", {"stage": "memory"})

        latest = self._sched._latest(job_id)
        if latest is None:
            raise ValueError("unknown job")
        job = self._sched._job_record(job_id, latest)
        if job is None:
            raise ValueError("missing job record")
        if job.get("job_id") != job_id or job.get("job_revision") != job_revision:
            raise ValueError("job identity")

        project = self._journal.project_id
        if not isinstance(scope, tuple) or len(scope) != 7:
            raise ValueError("scope")
        if not protocol._id(scope[6]):
            raise ValueError("operation id")
        if (scope[0] != project
                or scope[1] != job_id
                or scope[2] != job_revision
                or scope[3] != job["base"]["tree"]
                or scope[4] != job["base"]["selection"]
                or scope[5] != job["policy_ref"]):
            raise ValueError("scope")

        if head != job["base"]["revision"]:
            raise ValueError("head")

        from .trees import _digest

        seen = set()
        for path, _data in base_tree:
            if not isinstance(path, str):
                raise ValueError("base path")
            if path in seen:
                raise ValueError("duplicate base path")
            seen.add(path)
        if seen != paths:
            raise ValueError("base paths")
        if job["base"]["tree"] != _digest("base", tuple(base_tree)):
            raise ValueError("base tree")
        if job["base"]["selection"] != _digest("paths", tuple(sorted(paths))):
            raise ValueError("base selection")

        if policy != job["policy_ref"]:
            raise ValueError("policy")

        if (account.project != project
                or account.job != job_id
                or account.actor != lease_event["actor"]):
            raise ValueError("account")

        read_scope = frozenset(job["scope"]["read"])
        write_scope = frozenset(job["scope"]["write"])
        if not paths <= read_scope:
            raise ValueError("read scope")
        if op_path not in write_scope or op_path not in paths:
            raise ValueError("write scope")

        if (attempt_record.get("attempt_id") != attempt_id
                or attempt_record.get("generation") != generation
                or attempt_record.get("expires_at") != expires_at
                or attempt_record.get("reservation_ref") != resource_request_id
                or attempt_record.get("job_id") != job_id
                or attempt_record.get("job_revision") != job_revision):
            raise ValueError("attempt record mismatch")
        if time.time() >= expires_at:
            raise ValueError("attempt expired")

        base_map = dict(base_tree)
        for path in paths:
            if path not in base_map:
                raise ValueError("path not in base")

        wall0 = time.monotonic()
        cpu0 = time.process_time()

        def finish(status, detail, *, keep=False, settle=True):
            if not keep:
                try:
                    self._pre.cancel()
                except Exception:
                    return ("uncertain", {"stage": "teardown"})
            if settle:
                try:
                    self._settle(
                        resource_request_id, receipt_id, wall0, cpu0, snapshot_bytes
                    )
                except Exception:
                    return ("uncertain", {"stage": "settle"})
            return (status, detail)

        if self._revoked():
            return finish("aborted", {"stage": "revoked"}, settle=False)

        try:
            reserved = self._budget.reserve(resource_request_id, account, maximum)
        except Exception:
            return finish("failed", {"stage": "reserve"}, settle=False)
        if reserved is False:
            return finish("failed", {"stage": "reserve"}, settle=False)

        try:
            leased = self._sched.lease(lease_event, attempt_record)
        except Exception:
            return finish("failed", {"stage": "lease"})
        if leased is False:
            return finish("failed", {"stage": "lease"}, settle=False)

        if self._revoked():
            return finish("aborted", {"stage": "revoked"})

        try:
            started = self._pre.start(scope, attempt_id, facts, expires_at)
        except Exception:
            return finish("failed", {"stage": "preflight"})

        if isinstance(started, Question):
            try:
                exhausted = self._sched._exhausted(job_id)
                if exhausted:
                    if not self._lease_current(
                            job_id, attempt_id, generation, expires_at):
                        return finish(
                            "uncertain", {"stage": "attempt_limit"},
                            settle=False)
                    if self._sched._has_pending_permit(attempt_record):
                        return finish(
                            "uncertain", {"stage": "attempt_limit"},
                            settle=False)
            except Exception:
                return finish(
                    "uncertain", {"stage": "attempt_limit"}, settle=False)
            if exhausted:
                result = finish("failed", {"stage": "attempt_limit"})
                if (result[0] != "failed"
                        or self._reservation_outstanding(resource_request_id)):
                    return ("uncertain", {"stage": "attempt_limit"})
                try:
                    event = self._event(
                        "job.closed", "failed", attempt_id,
                        job_id=job_id, job_revision=job_revision,
                        actor=lease_event["actor"])
                    event["reason"] = "attempt_limit"
                    if self._revoked():
                        return ("uncertain", {"stage": "attempt_limit"})
                    self._sched.commit(event, attempt_id, generation)
                except Exception:
                    return ("uncertain", {"stage": "attempt_limit"})
                return result
            if self._revoked():
                return finish("aborted", {"stage": "revoked"})
            try:
                event = self._event(
                    "decision.required", "waiting_input", attempt_id,
                    job_id=job_id,
                    job_revision=job_revision,
                    actor=lease_event["actor"],
                )
                self._sched.commit(event, attempt_id, generation)
            except Exception:
                return finish("failed", {"stage": "decision.required"})
            return finish(
                "waiting_input", {"question": started}, keep=True
            )

        permit = started
        live = self._live(permit, scope)
        if live is None:
            return finish("uncertain", {"stage": "pre-progress"})
        if not live:
            return finish("aborted", {"stage": "pre-progress"})

        try:
            event = self._event(
                "attempt.progress", "running", attempt_id,
                job_id=job_id,
                job_revision=job_revision,
                actor=lease_event["actor"],
            )
            self._sched.commit(event, attempt_id, generation)
        except Exception:
            return finish("failed", {"stage": "progress"})

        live = self._live(permit, scope)
        if live is None:
            return finish("uncertain", {"stage": "pre-edit"})
        if not live:
            return finish("aborted", {"stage": "pre-edit"})

        if not self._lease_current(job_id, attempt_id, generation, expires_at):
            return finish("aborted", {"stage": "stale"})

        current = base_map[op_path]
        if hashlib.sha256(current).hexdigest() != sha:
            return finish("failed", {"stage": "digest"})

        try:
            new_bytes = edit_range(
                current,
                sha256=sha,
                offset=operation["offset"],
                expected=operation["expected"],
                replacement=operation["replacement"],
                max_bytes=operation["max_bytes"],
            )
        except Exception:
            return finish("uncertain", {"stage": "edit"}, settle=False)

        try:
            build = make_build(
                base_tree,
                paths,
                (),
                ((op_path, sha, new_bytes),),
                head=head,
                destination=destination,
                policy=policy,
                verifier=verifier,
            )
        except Exception:
            return finish("failed", {"stage": "build"})

        live = self._live(permit, scope)
        if live is None:
            return finish("uncertain", {"stage": "pre-ready"})
        if not live:
            return finish("aborted", {"stage": "pre-ready"})

        if not self._lease_current(job_id, attempt_id, generation, expires_at):
            return finish("aborted", {"stage": "stale"})

        try:
            event = self._event(
                "candidate.ready", "verifying", attempt_id,
                job_id=job_id,
                job_revision=job_revision,
                actor=lease_event["actor"],
            )
            self._sched.commit(event, attempt_id, generation)
        except Exception:
            return finish("uncertain", {"stage": "ready"}, settle=False)

        return finish("ready", {"build": build})

    def answer(self, *, job_id, scope, actor, purpose, question_id, value,
               receipt_id=None):
        if not protocol._id(job_id) or not protocol._id(question_id):
            raise ValueError("ids")
        if receipt_id is not None and not protocol._id(receipt_id):
            raise ValueError("receipt")
        if not isinstance(scope, tuple) or len(scope) != 7:
            raise ValueError("scope")
        if scope[1] != job_id:
            raise ValueError("scope")

        with self._sched.guard(self._sched.owner, self._sched.epoch):
            if self._decision_recorded(job_id, question_id, scope[2]):
                lease = self._lease_for(job_id, question_id)
                if (lease is None
                        or lease.get("actor") != actor
                        or lease.get("job_revision") != scope[2]):
                    raise ValueError("lease actor")
                payload_ref = self._decision_payload_ref(
                    job_id, question_id, scope[2])
                if (isinstance(payload_ref, str)
                        and payload_ref.startswith("rcpt_")):
                    if receipt_id != payload_ref:
                        raise ValueError("receipt mismatch")
                    return False
                if receipt_id is not None:
                    if receipt_id != payload_ref:
                        raise ValueError("receipt mismatch")
                    return False
                event = self._event(
                    "decision.recorded", "queued", question_id,
                    job_id=job_id,
                    job_revision=scope[2],
                    actor=actor,
                )
                result = self._pre.answer(
                    scope, actor, purpose, question_id, value
                )
                if result is False:
                    return False
                raise ValueError("answer state mismatch")

            latest = self._sched._latest(job_id)
            if latest is None:
                raise ValueError("unknown job")
            previous = latest.get("event") or {}
            if (previous.get("type") != "decision.required"
                    or previous.get("state") != "waiting_input"
                    or previous.get("attempt_id") != question_id
                    or previous.get("job_revision") != scope[2]
                    or previous.get("job_id") != job_id):
                raise ValueError("not waiting")

            attempt = self._latest_attempt(job_id, latest)
            if attempt is None or attempt.get("attempt_id") != question_id:
                raise ValueError("attempt mismatch")
            if (attempt.get("owner") != self._sched.owner
                    or attempt.get("epoch") != self._sched.epoch):
                raise ValueError("owner or epoch mismatch")

            lease = self._lease_for(job_id, question_id)
            if (lease is None
                    or lease.get("actor") != actor
                    or lease.get("job_revision") != scope[2]):
                raise ValueError("lease actor")

            event = self._event(
                "decision.recorded", "queued", question_id,
                job_id=job_id,
                job_revision=scope[2],
                actor=actor,
            )
            duplicate = self._sched._find_event_projection(job_id, event)
            if duplicate is not None:
                result = self._pre.answer(
                    scope, actor, purpose, question_id, value
                )
                if result is False:
                    return False
                raise ValueError("answer state mismatch")

            if self._sched._exhausted(job_id):
                raise ValueError("attempt limit")
            self._pre.answer(scope, actor, purpose, question_id, value)
            expected = self._sched._current_seq(job_id)
            try:
                if receipt_id is not None:
                    event["payload_ref"] = receipt_id
                    protocol.validate(event)
                self._journal.append(event, expected=expected)
            except Exception:
                try:
                    self._pre.cancel()
                except Exception:
                    pass
                raise
        return True

    def pause(self, job_id, attempt_id):
        if not protocol._id(job_id) or not protocol._id(attempt_id):
            raise ValueError("ids")
        with self._sched.guard(self._sched.owner, self._sched.epoch):
            latest = self._sched._latest(job_id)
            if latest is None:
                raise ValueError("unknown job")
            previous = latest.get("event") or {}
            attempt = self._latest_attempt(job_id, latest)
            if attempt is None or attempt.get("attempt_id") != attempt_id:
                raise ValueError("attempt mismatch")
            if (attempt.get("owner") != self._sched.owner
                    or attempt.get("epoch") != self._sched.epoch):
                raise ValueError("owner or epoch mismatch")
            if time.time() >= attempt.get("expires_at", 0):
                raise ValueError("lease expired")
            if previous.get("state") not in ("preflight", "running"):
                raise ValueError("job cannot be paused")
            if (attempt.get("job_id") != job_id
                    or attempt.get("job_revision") != previous.get("job_revision")):
                raise ValueError("revision mismatch")

            lease = self._lease_for(job_id, attempt_id)
            if (lease is None
                    or lease.get("actor") is None
                    or lease.get("job_revision") != attempt.get("job_revision")):
                raise ValueError("lease mismatch")

            event = self._event(
                "job.paused", "paused", attempt_id,
                job_id=job_id,
                job_revision=attempt.get("job_revision"),
                actor=lease.get("actor"),
            )
            if self._sched._find_event_projection(job_id, event) is not None:
                return False
            expected = self._sched._current_seq(job_id)
            self._journal.append(event, expected=expected)
        return True

    def resume(self, job_id):
        if not protocol._id(job_id):
            raise ValueError("id")
        with self._sched.guard(self._sched.owner, self._sched.epoch):
            latest = self._sched._latest(job_id)
            if latest is None:
                raise ValueError("unknown job")
            previous = latest.get("event") or {}
            if previous.get("state") != "paused":
                raise ValueError("not paused")

            attempt_id = previous.get("attempt_id")
            if not protocol._id(attempt_id):
                raise ValueError("attempt mismatch")
            attempt = self._latest_attempt(job_id, latest)
            if attempt is None or attempt.get("attempt_id") != attempt_id:
                raise ValueError("attempt mismatch")
            if (attempt.get("job_id") != job_id
                    or attempt.get("job_revision") != previous.get("job_revision")):
                raise ValueError("revision mismatch")
            if self._sched._has_pending_permit(attempt):
                raise ValueError("cleanup pending")

            ref = attempt.get("reservation_ref")
            if not protocol._id(ref):
                raise ValueError("reservation mismatch")
            if self._reservation_outstanding(ref):
                raise ValueError("reservation not settled")

            lease = self._lease_for(job_id, attempt_id)
            if (lease is None
                    or lease.get("actor") is None
                    or lease.get("job_revision") != previous.get("job_revision")):
                raise ValueError("lease mismatch")

            event = self._event(
                "job.resumed", "queued", None,
                job_id=job_id,
                job_revision=previous.get("job_revision"),
                actor=lease.get("actor"),
            )
            if self._sched._find_event_projection(job_id, event) is not None:
                return False
            expected = self._sched._current_seq(job_id)
            self._journal.append(event, expected=expected)
        return True

    def expire(self, *, event, retired, budget_after=None):
        if retired is not True:
            raise ValueError("retirement confirmation required")
        if budget_after is not None:
            raise ValueError("budget_after disallowed")
        event = protocol.validate(event)
        latest = self._sched._latest(event["job_id"])
        if latest is None:
            raise ValueError("unknown job")
        attempt = self._latest_attempt(event["job_id"], latest)
        if attempt is None:
            raise ValueError("no lease to expire")
        if event.get("attempt_id") != attempt.get("attempt_id"):
            raise ValueError("attempt id mismatch")
        ref = attempt.get("reservation_ref")
        if not protocol._id(ref):
            raise ValueError("reservation mismatch")
        if self._reservation_outstanding(ref):
            raise ValueError("reservation not settled")
        return self._sched.expire(event, retired=True)

    def _restore_target(self, job_id, scope, actor, question_id, facts):
        if not (protocol._id(job_id)
                and protocol._id(question_id)
                and protocol._id(actor)):
            raise ValueError("ids")
        if not isinstance(scope, tuple) or len(scope) != 7:
            raise ValueError("scope")
        if scope[0] != self._journal.project_id:
            raise ValueError("scope")
        if scope[1] != job_id:
            raise ValueError("scope")
        if type(scope[2]) is not int or scope[2] <= 0:
            raise ValueError("scope")
        if not isinstance(facts, dict):
            raise ValueError("facts")

        latest = self._sched._latest(job_id)
        if latest is None:
            raise ValueError("unknown job")
        previous = latest.get("event") or {}
        if (previous.get("job_id") != job_id
                or previous.get("job_revision") != scope[2]
                or previous.get("attempt_id") != question_id
                or previous.get("actor") != actor):
            raise ValueError("event mismatch")

        attempt = self._latest_attempt(job_id, latest)
        if attempt is None or attempt.get("attempt_id") != question_id:
            raise ValueError("attempt mismatch")
        if (attempt.get("job_id") != job_id
                or attempt.get("job_revision") != scope[2]):
            raise ValueError("revision mismatch")
        if (attempt.get("owner") != self._sched.owner
                or attempt.get("epoch") != self._sched.epoch):
            raise ValueError("owner or epoch mismatch")
        expires_at = attempt.get("expires_at")
        if type(expires_at) is not int or expires_at <= 0:
            raise ValueError("expiry")
        if time.time() >= expires_at:
            raise ValueError("expired")

        lease = self._lease_for(job_id, question_id)
        if (lease is None
                or lease.get("actor") != actor
                or lease.get("job_revision") != scope[2]):
            raise ValueError("lease mismatch")
        if self._sched._has_pending_permit(attempt):
            raise ValueError("pending hold")
        ref = attempt.get("reservation_ref")
        if not protocol._id(ref):
            raise ValueError("reservation mismatch")
        if self._reservation_outstanding(ref):
            raise ValueError("pending hold")
        return previous, attempt, expires_at

    def restore_question(self, *, job_id, scope, actor, question_id, facts):
        """Recover a pending preflight question without changing the journal.

        Host obligations: supply a fresh Preflight configured with the original
        scope, actor, catalog, authorize, and drop callbacks; supply the exact
        trusted immutable facts from the original attempt; run under the current
        scheduler owner and epoch against the reopened journal; do not reuse this
        Preflight for another attempt. The host must not synthesize answers or
        expect this call to record a decision.
        """
        with self._sched.guard(self._sched.owner, self._sched.epoch):
            if self._revoked():
                raise PermissionError("revoked")

            previous, attempt, expires_at = self._restore_target(
                job_id, scope, actor, question_id, facts)
            if (previous.get("type") != "decision.required"
                    or previous.get("state") != "waiting_input"):
                raise ValueError("not waiting")

            try:
                restored = self._pre.start(
                    scope, question_id, facts, expires_at
                )
            except Exception:
                try:
                    self._pre.cancel()
                except Exception:
                    pass
                raise

            if (not isinstance(restored, Question)
                    or restored.id != question_id
                    or restored.scope != scope
                    or restored.actor != actor
                    or restored.expires != expires_at):
                try:
                    self._pre.cancel()
                except Exception:
                    pass
                raise ValueError("question mismatch")

            if self._revoked():
                try:
                    self._pre.cancel()
                except Exception:
                    pass
                raise PermissionError("revoked")

            return restored

    def restore_answer(self, *, job_id, scope, actor, question_id, facts,
                       receipt_id, value):
        """Recover a recorded decision without appending to the journal.

        Host obligations mirror restore_question. The receipt_id must match the
        recorded decision payload_ref exactly, and value must come from a
        trusted resolver reading durable pending or acked TeamAPI storage. Do
        not reuse the Preflight for another attempt.
        """
        if not protocol._id(receipt_id):
            raise ValueError("receipt")
        with self._sched.guard(self._sched.owner, self._sched.epoch):
            if self._revoked():
                raise PermissionError("revoked")
            previous, attempt, expires_at = self._restore_target(
                job_id, scope, actor, question_id, facts)
            if (previous.get("type") != "decision.recorded"
                    or previous.get("state") != "queued"):
                raise ValueError("not recorded")
            if previous.get("payload_ref") != receipt_id:
                raise ValueError("receipt mismatch")
            try:
                restored = self._pre.start(
                    scope, question_id, facts, expires_at
                )
            except Exception:
                try:
                    self._pre.cancel()
                except Exception:
                    pass
                raise
            if (not isinstance(restored, Question)
                    or restored.id != question_id
                    or restored.scope != scope
                    or restored.actor != actor
                    or restored.expires != expires_at):
                try:
                    self._pre.cancel()
                except Exception:
                    pass
                raise ValueError("question mismatch")
            accepted = self._pre.answer(
                scope, actor, restored.purpose, question_id, value)
            if accepted is not True:
                try:
                    self._pre.cancel()
                except Exception:
                    pass
                raise ValueError("answer mismatch")
            if self._revoked():
                try:
                    self._pre.cancel()
                except Exception:
                    pass
                raise PermissionError("revoked")
            return restored
