"""Per-action permission checks for trusted callers, with or without a queue."""

import re
from dataclasses import dataclass

PURPOSES = frozenset((
    "observe", "persist", "warn", "propose", "edit_copy", "share", "publish",
    "review", "delegate", "answer", "infer", "administer", "purge",
))
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}")


def _identifier(value):
    return type(value) is str and _ID.fullmatch(value)


def _number(value, minimum=0):
    return type(value) is int and minimum <= value < 2**53


@dataclass(frozen=True)
class Scope:
    project_id: str
    actor: str
    policy_ref: str
    purpose: str
    object_id: str
    revision: int
    destination: str

    def __post_init__(self):
        if not all(map(_identifier, (self.project_id, self.actor, self.policy_ref,
                                     self.purpose, self.object_id, self.destination))):
            raise PermissionError("invalid_identifier")
        if self.purpose not in PURPOSES or not _number(self.revision, 1):
            raise PermissionError("invalid_scope")
        if self.purpose == "infer" and self.destination == "local":
            raise PermissionError("missing_provider")
        if self.destination != "local" and self.purpose not in ("infer", "share", "publish", "delegate"):
            raise PermissionError("invalid_destination")


@dataclass(frozen=True)
class Limits:
    bytes: int
    seconds: int
    cost_microusd: int
    retain_until: int

    def __post_init__(self):
        if not (_number(self.bytes) and _number(self.seconds, 1)
                and _number(self.cost_microusd) and _number(self.retain_until)):
            raise PermissionError("invalid_limits")


@dataclass(frozen=True)
class Grant:
    grant_id: str
    scope: Scope
    epoch: int
    valid_from: int
    expires_at: int
    limits: Limits

    def __post_init__(self):
        if not (_identifier(self.grant_id) and type(self.scope) is Scope
                and type(self.limits) is Limits and _number(self.epoch, 1)
                and _number(self.valid_from) and _number(self.expires_at)
                and self.valid_from < self.expires_at):
            raise PermissionError("invalid_grant")
        if self.scope.purpose == "persist":
            if not self.valid_from < self.limits.retain_until <= self.expires_at:
                raise PermissionError("invalid_retention")
        elif self.limits.retain_until:
            raise PermissionError("persistence_denied")
        if self.limits.cost_microusd and self.scope.purpose not in ("infer", "delegate"):
            raise PermissionError("spend_denied")


def require(grant, scope, *, epoch, now, revoked, limits):
    """Raise PermissionError unless the live authority permits this bounded action."""
    if type(grant) is not Grant or type(scope) is not Scope or scope != grant.scope:
        raise PermissionError("scope_denied")
    if revoked is not False or not _number(epoch, 1) or epoch != grant.epoch:
        raise PermissionError("authority_denied")
    if not _number(now) or not grant.valid_from <= now < grant.expires_at:
        raise PermissionError("outside_window")
    cap = grant.limits
    if (type(limits) is not Limits or limits.bytes > cap.bytes or limits.seconds > cap.seconds
            or limits.seconds > grant.expires_at - now or limits.cost_microusd > cap.cost_microusd
            or limits.retain_until > cap.retain_until):
        raise PermissionError("limit_exceeded")
    if scope.purpose == "persist" and limits.retain_until < now + limits.seconds:
        raise PermissionError("retention_expired")
