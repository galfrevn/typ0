"""Host bridge from pending TeamAPI answer commands to Runner.answer."""

from .policy import Scope

_ANSWER_FIELDS = (
    "job_id",
    "scope",
    "authorization",
    "actor",
    "purpose",
    "question_id",
    "value",
)


class DispatchError(Exception):
    """Raised when a pending command cannot be confirmed safely."""


class UnsupportedCommand(DispatchError):
    """Raised for commands or runner APIs that are not supported."""


def _text(value):
    return type(value) is str and bool(value)


def _coordinator_checker(fn, credential, tenant, project):
    if not callable(fn):
        raise DispatchError("coordinator validator required")
    actor = fn(credential, tenant, project)
    if not _text(actor):
        raise DispatchError("trusted coordinator denied")
    return actor


def _answer_plan(resolver, record, receipt_id, coordinator):
    if not callable(resolver):
        raise DispatchError("actor mapping required")
    plan = resolver(record, receipt_id, coordinator)
    if not isinstance(plan, dict):
        raise DispatchError("invalid answer plan")
    for key in _ANSWER_FIELDS:
        if key not in plan:
            raise DispatchError("missing answer field: " + key)
    return plan


def _record_choice(record):
    has_choice = "choice" in record
    has_value = "value" in record
    if not (has_choice or has_value):
        raise DispatchError("missing choice")
    if has_choice and has_value and record["choice"] != record["value"]:
        raise DispatchError("choice mismatch")
    return record["choice"] if has_choice else record["value"]


def _validate_plan(record, project, plan):
    job_id = plan["job_id"]
    scope = plan["scope"]
    authorization = plan["authorization"]
    actor = plan["actor"]
    purpose = plan["purpose"]
    question_id = plan["question_id"]
    value = plan["value"]

    if not (_text(job_id) and _text(actor) and _text(purpose)
            and _text(question_id)):
        raise DispatchError("invalid identity")
    if type(authorization) is not Scope:
        raise DispatchError("authorization scope required")

    if not isinstance(scope, tuple) or len(scope) != 7:
        raise DispatchError("invalid runner scope")
    if not all(_text(scope[index]) for index in (3, 4, 5, 6)):
        raise DispatchError("invalid runner scope")
    if scope[0] != project or scope[1] != job_id:
        raise DispatchError("scope identity")
    revision = scope[2]
    if type(revision) is not int or revision <= 0:
        raise DispatchError("invalid revision")

    if record.get("project_id") != project:
        raise DispatchError("project mismatch")
    if record.get("actor") != actor:
        raise DispatchError("actor mismatch")
    if record.get("object_id") != job_id:
        raise DispatchError("job mismatch")
    expected = record.get("expected_revision")
    if type(expected) is not int or expected != revision:
        raise DispatchError("stale revision")
    if record.get("question_id") != question_id:
        raise DispatchError("question mismatch")
    if _record_choice(record) != value:
        raise DispatchError("choice mismatch")

    if purpose != "resolve":
        raise DispatchError("purpose must be resolve")
    if authorization.destination != "local":
        raise DispatchError("destination must be local")

    if (authorization.project_id != project
            or authorization.actor != actor
            or authorization.object_id != job_id
            or authorization.revision != revision
            or authorization.purpose != "answer"
            or authorization.policy_ref != scope[5]
            or authorization.destination != "local"):
        raise DispatchError("authorization scope mismatch")

    return job_id, scope, actor, purpose, question_id, value, revision


def dispatch_pending(api, credential, tenant, project, runner,
                     validate_coordinator, resolve_answer, *, limit=64):
    """Process one bounded batch of pending commands.

    validate_coordinator(credential, tenant, project) must return the trusted
    coordinator identity or raise. resolve_answer(record, receipt_id,
    coordinator) must authorize the exact pending actor and choice and return
    a mapping containing job_id, runner scope, authorization Scope, actor,
    purpose, question_id, and value for Runner.answer.
    """
    if not _text(tenant) or not _text(project):
        raise DispatchError("invalid tenant or project")
    if type(limit) is not int or limit < 1 or limit > 128:
        raise DispatchError("invalid limit")

    pending = getattr(api, "pending", None)
    acknowledge = getattr(api, "acknowledge", None)
    if not callable(pending) or not callable(acknowledge):
        raise UnsupportedCommand("TeamAPI pending or acknowledge unsupported")

    answer = getattr(runner, "answer", None)
    recorded_fn = getattr(runner, "_decision_recorded", None)
    lease_fn = getattr(runner, "_lease_for", None)
    if not (callable(answer) and callable(recorded_fn) and callable(lease_fn)):
        raise UnsupportedCommand("Runner decision evidence unsupported")
    payload_ref_fn = getattr(runner, "_decision_payload_ref", None)
    restore_answer = getattr(runner, "restore_answer", None)
    restore_question = getattr(runner, "restore_question", None)

    coordinator = _coordinator_checker(
        validate_coordinator, credential, tenant, project
    )

    def confirmed(job_id, question_id, actor, revision, value, receipt_id):
        if not recorded_fn(job_id, question_id, revision):
            return False
        lease = lease_fn(job_id, question_id)
        if not (isinstance(lease, dict)
                and lease.get("job_id") == job_id
                and lease.get("attempt_id") == question_id
                and lease.get("actor") == actor
                and lease.get("job_revision") == revision):
            return False
        durable_ref = None
        if callable(payload_ref_fn):
            durable_ref = payload_ref_fn(job_id, question_id, revision)
        if receipt_id is not None and durable_ref == receipt_id:
            return True
        if (durable_ref is not None
                and ((receipt_id is not None
                      and receipt_id.startswith("rcpt_"))
                     or (isinstance(durable_ref, str)
                         and durable_ref.startswith("rcpt_")))):
            return False
        pre = getattr(runner, "_pre", None)
        if pre is None:
            return False
        if getattr(pre, "_terminal", False) is True:
            return False
        answered = getattr(pre, "_answered", None)
        if not isinstance(answered, dict):
            return False
        return answered.get(question_id) == value

    def call_answer(job_id, scope, actor, purpose, question_id, value, receipt_id):
        return answer(
            job_id=job_id,
            scope=scope,
            actor=actor,
            purpose=purpose,
            question_id=question_id,
            value=value,
            receipt_id=receipt_id,
        )

    def needs_restore(question_id):
        pre = getattr(runner, "_pre", None)
        if pre is None:
            return False
        if getattr(pre, "_terminal", False) is True:
            return True
        used = getattr(pre, "_used", None)
        if not isinstance(used, set):
            return False
        return question_id not in used

    batch = pending(credential, tenant, project, limit)
    if not isinstance(batch, list):
        raise DispatchError("invalid pending result")
    if len(batch) > limit:
        raise DispatchError("pending limit exceeded")

    processed = []
    for item in batch:
        if not isinstance(item, dict):
            raise DispatchError("invalid pending item")
        receipt_id = item.get("receipt_id")
        record = item.get("record")
        if not _text(receipt_id) or not isinstance(record, dict):
            raise DispatchError("invalid pending item")

        if record.get("action") != "answer":
            continue

        plan = _answer_plan(resolve_answer, record, receipt_id, coordinator)
        (job_id, scope, actor, purpose, question_id,
         value, revision) = _validate_plan(record, project, plan)
        original_facts = plan.get("original_facts")
        if original_facts is not None and not isinstance(original_facts, dict):
            raise DispatchError("invalid original facts")

        recorded_before = recorded_fn(job_id, question_id, revision)
        if (not recorded_before
                and needs_restore(question_id)
                and original_facts is not None
                and callable(restore_question)):
            restore_question(
                job_id=job_id,
                scope=scope,
                actor=actor,
                question_id=question_id,
                facts=original_facts,
            )

        before = confirmed(
            job_id, question_id, actor, revision, value, receipt_id)
        try:
            result = call_answer(
                job_id, scope, actor, purpose, question_id, value, receipt_id
            )
        except Exception:
            if not confirmed(
                    job_id, question_id, actor, revision, value, receipt_id):
                raise
            replay = call_answer(
                job_id, scope, actor, purpose, question_id, value, receipt_id
            )
            if replay is not False:
                raise DispatchError("answer replay mismatch")
            if not confirmed(
                    job_id, question_id, actor, revision, value, receipt_id):
                raise DispatchError("decision evidence mismatch")
        else:
            if result is not True and result is not False:
                raise DispatchError("invalid answer result")
            if not confirmed(
                    job_id, question_id, actor, revision, value, receipt_id):
                raise DispatchError("decision not durable")
            if before and result is not False:
                raise DispatchError("answer replay mismatch")

        if not confirmed(
                job_id, question_id, actor, revision, value, receipt_id):
            raise DispatchError("decision evidence mismatch")

        if needs_restore(question_id):
            if original_facts is None:
                raise DispatchError("original facts required")
            if not callable(restore_answer):
                raise DispatchError("restore_answer unsupported")
            if not callable(payload_ref_fn):
                raise DispatchError("decision receipt unsupported")
            if payload_ref_fn(job_id, question_id, revision) != receipt_id:
                raise DispatchError("decision receipt mismatch")
            restore_answer(
                job_id=job_id,
                scope=scope,
                actor=actor,
                question_id=question_id,
                facts=original_facts,
                receipt_id=receipt_id,
                value=value,
            )

        coordinator_now = _coordinator_checker(
            validate_coordinator, credential, tenant, project
        )
        if coordinator_now != coordinator:
            raise DispatchError("coordinator changed")
        plan_now = _answer_plan(resolve_answer, record, receipt_id, coordinator_now)
        if plan_now != plan:
            raise DispatchError("plan changed")

        acknowledged = acknowledge(
            credential, tenant, project, receipt_id
        )
        if acknowledged is not True and acknowledged is not False:
            raise DispatchError("invalid acknowledgement result")
        processed.append(receipt_id)

    return processed


dispatch = dispatch_pending
