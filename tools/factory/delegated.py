from contextvars import ContextVar
from hashlib import sha256
import time

from .mediator import TrustedInferenceMediator
from .resources import Account

_ACTIVE = ContextVar("delegated_request", default=None)
_PURPOSE = "infer"
_PROFILES = frozenset({"local_mediated", "remote_mediated"})


def _token(value):
    return (type(value) is str and 0 < len(value) <= 512
            and all(33 <= ord(ch) <= 126 for ch in value))


def _positive(value):
    return type(value) is int and value > 0


class Delegated:
    def __init__(self, scheduler, mediator_type, budget, authority,
                 receipt_verifier, providers, outbound_scope):
        journal = getattr(scheduler, "journal", None)
        self._project_id = getattr(journal, "project_id", None)
        if not _token(self._project_id):
            raise ValueError("invalid_project")
        if not _token(getattr(scheduler, "owner", None)):
            raise ValueError("invalid_owner")
        if not _positive(getattr(scheduler, "epoch", None)):
            raise ValueError("invalid_epoch")
        if not (callable(getattr(scheduler, "_latest", None))
                and callable(getattr(scheduler, "_job_record", None))
                and callable(getattr(scheduler, "guard", None))):
            raise ValueError("invalid_scheduler")
        if mediator_type is not TrustedInferenceMediator:
            raise ValueError("invalid_delegated_trust")
        if not (callable(authority) and callable(outbound_scope)):
            raise ValueError("invalid_delegated_trust")
        self._scheduler = scheduler
        self._base_authority = authority
        self._outbound_scope = outbound_scope
        self._mediator = mediator_type(
            budget, self._authorize, receipt_verifier, providers)
        if (type(self._mediator) is not TrustedInferenceMediator
                or not callable(getattr(self._mediator, "invoke", None))
                or not callable(getattr(self._mediator, "reconcile", None))):
            raise ValueError("invalid_mediator")

    def _parts(self, job_id):
        projection = self._scheduler._latest(job_id)
        if not isinstance(projection, dict):
            return None, None, None
        event = projection.get("event")
        records = projection.get("records")
        attempt = records.get("attempt") if isinstance(records, dict) else None
        job = self._scheduler._job_record(job_id, projection)
        return event, attempt, job

    def _live(self, ctx):
        guard = self._scheduler.guard
        with guard(self._scheduler.owner, self._scheduler.epoch):
            event, attempt, job = self._parts(ctx["job_id"])
            if not (isinstance(event, dict) and isinstance(attempt, dict)
                    and isinstance(job, dict)):
                return False
            account = ctx.get("account")
            if type(account) is not Account:
                return False
            if account.project != self._project_id:
                return False
            if account.actor != ctx["actor"]:
                return False
            if account.job != ctx["job_id"]:
                return False
            if account.run != ctx["account_ref"]:
                return False
            if event.get("actor") != ctx["actor"]:
                return False
            if event.get("attempt_id") != ctx["attempt_id"]:
                return False
            if account.provider != ctx["provider"]:
                return False
            sid = ctx["job_id"]
            revision = ctx["job_revision"]
            if event.get("project_id") != self._project_id:
                return False
            if event.get("stream_kind") != "job" or event.get("stream_id") != sid:
                return False
            if event.get("job_id") != sid or event.get("job_revision") != revision:
                return False
            if event.get("state") != "running":
                return False
            if attempt.get("attempt_id") != ctx["attempt_id"]:
                return False
            if attempt.get("job_id") != sid or attempt.get("job_revision") != revision:
                return False
            if attempt.get("generation") != ctx["generation"]:
                return False
            if (attempt.get("owner") != self._scheduler.owner
                    or attempt.get("epoch") != self._scheduler.epoch):
                return False
            expires = attempt.get("expires_at")
            if type(expires) is not int or expires <= 0 or time.time() >= expires:
                return False
            if job.get("job_id") != sid or job.get("job_revision") != revision:
                return False
            profile = job.get("execution_profile")
            if profile not in _PROFILES:
                return False
            if job.get("model_ref") != ctx["model"]:
                return False
            return True

    def _job_limit_ok(self, ctx, scope):
        with self._scheduler.guard(self._scheduler.owner, self._scheduler.epoch):
            _, _, job = self._parts(ctx["job_id"])
            if not isinstance(job, dict):
                return False
            if (job.get("job_id") != ctx["job_id"]
                    or job.get("job_revision") != ctx["job_revision"]):
                return False
            limits = job.get("limits")
            if not isinstance(limits, dict):
                return False
            job_cost = limits.get("cost_microusd")
            if not _positive(job_cost):
                return False
            max_spend = scope.get("max_spend")
            cost = getattr(max_spend, "cost_microusd", None)
            if type(cost) is not int or cost < 0 or job_cost < cost:
                return False
            return True

    def _authorize(self, **scope):
        ctx = _ACTIVE.get()
        if ctx is None:
            return False
        ctx["last_scope"] = scope
        if scope.get("request_id") != ctx["request_id"]:
            return False
        if scope.get("account") is not ctx["account"]:
            return False
        if scope.get("generation") != ctx["generation"]:
            return False
        if scope.get("provider") != ctx["provider"]:
            return False
        if scope.get("model") != ctx["model"]:
            return False
        if scope.get("data_permission") != ctx["data_permission"]:
            return False
        if scope.get("prompt_hash") != ctx["prompt_hash"]:
            return False
        if not self._live(ctx) or not self._job_limit_ok(ctx, scope):
            return False
        if self._base_authority(**scope) is not True:
            return False
        allowed = self._outbound_scope(
            actor=ctx["actor"],
            account=ctx["account_ref"],
            provider=ctx["provider"],
            model=ctx["model"],
            purpose=_PURPOSE,
            payload=ctx["prompt"],
        )
        if allowed is not True:
            return False
        if not self._live(ctx) or not self._job_limit_ok(ctx, scope):
            return False
        return True

    def invoke(self, request_id, actor, account_ref, account, job_id,
               job_revision, attempt_id, generation, prompt,
               data_permission, max_output_tokens):
        for value in (request_id, actor, account_ref, job_id,
                      attempt_id, data_permission):
            if not _token(value):
                raise ValueError("invalid_delegated_request")
        if not _positive(job_revision) or not _positive(generation):
            raise ValueError("invalid_delegated_request")
        if not _positive(max_output_tokens):
            raise ValueError("invalid_delegated_request")
        if type(prompt) is not bytes:
            raise ValueError("invalid_prompt")
        if type(account) is not Account:
            raise ValueError("invalid_account")
        try:
            account.keys()
        except ValueError:
            raise ValueError("invalid_account")
        if account_ref != account.run:
            raise PermissionError("account_ref_mismatch")
        provider = account.provider
        if not _token(provider):
            raise ValueError("invalid_account")

        _, _, job = self._parts(job_id)
        if not isinstance(job, dict):
            raise PermissionError("unknown_job")
        profile = job.get("execution_profile")
        if profile not in _PROFILES:
            raise PermissionError("profile_not_mediated")
        model = job.get("model_ref")
        if not _token(model):
            raise PermissionError("missing_model")

        ctx = {
            "request_id": request_id,
            "actor": actor,
            "account_ref": account_ref,
            "account": account,
            "provider": provider,
            "model": model,
            "purpose": _PURPOSE,
            "prompt": prompt,
            "prompt_hash": sha256(prompt).hexdigest(),
            "data_permission": data_permission,
            "job_id": job_id,
            "job_revision": job_revision,
            "attempt_id": attempt_id,
            "generation": generation,
            "last_scope": None,
        }
        marker = _ACTIVE.set(ctx)
        try:
            if not self._live(ctx):
                raise PermissionError("attempt_not_live")
            result = self._mediator.invoke(
                request_id, account, generation, prompt,
                data_permission, max_output_tokens)
            last_scope = ctx.get("last_scope")
            if not isinstance(last_scope, dict):
                raise PermissionError("missing_scope")
            if not self._authorize(**last_scope):
                raise PermissionError("authorization_revoked")
            return result
        finally:
            _ACTIVE.reset(marker)

    def reconcile(self, request_id, receipt, actual_microusd, evidence):
        if not _token(request_id) or not _token(receipt):
            raise ValueError("invalid_receipt_identity")
        return self._mediator.reconcile(
            request_id, receipt, actual_microusd, evidence)


DelegatedInference = Delegated
