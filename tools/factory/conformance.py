"""Host-only conformance evidence registry for public adapters."""
from collections import namedtuple

from tools.factory.protocol import _id


Surface = namedtuple(
    "Surface",
    [
        "task_id",
        "component",
        "version",
        "core",
        "profile",
        "combination",
        "provider",
        "os",
        "arch",
        "policy",
        "permissions_fingerprint",
        "verifier",
    ],
)

Event = namedtuple(
    "Event",
    [
        "seq",
        "kind",
        "surface",
        "actor",
        "mode",
        "cases",
        "proof_id",
        "issued",
        "expires",
        "now",
        "target_seq",
    ],
)

_CASES = (
    "invoke",
    "denied",
    "retry_dedup",
    "cancellation",
    "revocation",
    "expiry",
    "unsupported_version",
    "recovery",
    "malformed",
    "isolation",
)
_MODES = ("pending", "simulated", "live")
_MAX_CASES = 32
_MAX_COMBINATION = 64


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _valid_id(value):
    return isinstance(value, str) and _id(value) and "*" not in value


def _valid_surface(surface):
    if type(surface) is not Surface:
        return False
    if not all(
        _valid_id(value)
        for value in (
            surface.task_id,
            surface.component,
            surface.version,
            surface.core,
            surface.profile,
            surface.provider,
            surface.os,
            surface.arch,
            surface.policy,
            surface.permissions_fingerprint,
            surface.verifier,
        )
    ):
        return False
    combination = surface.combination
    if not isinstance(combination, tuple) or len(combination) > _MAX_COMBINATION:
        return False
    seen = set()
    for pair in combination:
        if (
            not isinstance(pair, tuple)
            or len(pair) != 2
            or not _valid_id(pair[0])
            or not _valid_id(pair[1])
            or pair in seen
        ):
            return False
        seen.add(pair)
    return True


def _valid_cases(cases):
    if not isinstance(cases, tuple) or len(cases) > _MAX_CASES:
        return False
    seen = set()
    for case in cases:
        if not _valid_id(case) or case in seen:
            return False
        seen.add(case)
    return True


def _sufficient(cases, surface):
    if any(case not in cases for case in _CASES):
        return False
    return not (surface.combination and "cross_adapter" not in cases)


class Registry:
    """Append-only registry with indexed current and certification state."""

    __slots__ = (
        "_events",
        "_current_submits",
        "_cert",
        "_revoked",
        "_blocked",
    )

    def __init__(self):
        self._events = []
        self._current_submits = {}
        self._cert = {}
        self._revoked = set()
        self._blocked = set()

    @property
    def events(self):
        """Immutable tuple snapshot of recorded events."""
        return tuple(self._events)

    def _monotonic(self, now):
        return _is_int(now) and (
            not self._events or now >= self._events[-1].now
        )

    def _terminal(self, surface):
        return surface in self._revoked or surface in self._blocked

    def _current(self, surface):
        return self._current_submits.get(surface)

    def _append(
        self,
        kind,
        surface,
        actor,
        now,
        mode=None,
        cases=(),
        proof_id=None,
        issued=None,
        expires=None,
        target_seq=None,
    ):
        event = Event(
            seq=len(self._events) + 1,
            kind=kind,
            surface=surface,
            actor=actor,
            mode=mode,
            cases=cases,
            proof_id=proof_id,
            issued=issued,
            expires=expires,
            now=now,
            target_seq=target_seq,
        )
        self._events.append(event)
        if kind == "submit":
            self._current_submits[surface] = event
            self._cert.pop(surface, None)
        elif kind == "review":
            self._cert[surface] = event
        elif kind == "revoke":
            self._revoked.add(surface)
            self._current_submits.pop(surface, None)
            self._cert.pop(surface, None)
        elif kind == "block":
            self._blocked.add(surface)
            self._current_submits.pop(surface, None)
            self._cert.pop(surface, None)
        return event

    def submit(self, surface, actor, mode, cases, proof_id, issued, expires, now):
        """Record an immutable submission event. Caller supplies trusted time."""
        if not (
            _valid_surface(surface)
            and _valid_id(actor)
            and mode in _MODES
            and _valid_cases(cases)
            and _valid_id(proof_id)
        ):
            raise ValueError("malformed submission")
        if not (
            _is_int(issued)
            and _is_int(expires)
            and self._monotonic(now)
        ):
            raise ValueError("invalid times")
        if not (issued <= now < expires):
            raise ValueError("stale or invalid validity window")
        if self._terminal(surface):
            raise ValueError("surface terminal")
        return self._append(
            "submit",
            surface,
            actor,
            now,
            mode=mode,
            cases=cases,
            proof_id=proof_id,
            issued=issued,
            expires=expires,
        )

    def review(self, surface, seq, reviewer, review_cb, now):
        """Record a review after trusted callback. Caller supplies trusted time."""
        if not (
            _valid_surface(surface)
            and _is_int(seq)
            and _valid_id(reviewer)
            and callable(review_cb)
            and self._monotonic(now)
        ):
            raise ValueError("malformed review")
        current = self._current(surface)
        if current is None or current.seq != seq:
            raise ValueError("stale or mismatched submission")
        if current.mode != "live":
            raise ValueError("only live can be reviewed")
        if reviewer == current.actor:
            raise ValueError("self review")
        if (
            not (current.issued <= now < current.expires)
            or now < current.now
        ):
            raise ValueError("invalid review time")
        if not _sufficient(current.cases, surface):
            raise ValueError("missing required cases")
        event_count = len(self._events)
        current_submit = current
        was_revoked = surface in self._revoked
        was_blocked = surface in self._blocked
        cert = self._cert.get(surface)
        if review_cb(current, reviewer) is not True:
            raise ValueError("review callback rejected")
        if (
            len(self._events) != event_count
            or self._current(surface) is not current_submit
            or (surface in self._revoked) != was_revoked
            or (surface in self._blocked) != was_blocked
            or self._cert.get(surface) is not cert
        ):
            raise ValueError("callback mutated registry")
        return self._append(
            "review",
            surface,
            reviewer,
            now,
            target_seq=seq,
        )

    def revoke(self, surface, actor, now):
        """Record an immutable revocation. Caller supplies trusted time."""
        if not (
            _valid_surface(surface)
            and _valid_id(actor)
            and self._monotonic(now)
        ):
            raise ValueError("malformed revoke")
        if surface in self._revoked:
            raise ValueError("already revoked")
        return self._append("revoke", surface, actor, now)

    def block(self, surface, actor, now):
        """Record an immutable block. Caller supplies trusted time."""
        if not (
            _valid_surface(surface)
            and _valid_id(actor)
            and self._monotonic(now)
        ):
            raise ValueError("malformed block")
        if self._terminal(surface):
            raise ValueError("surface terminal")
        return self._append("block", surface, actor, now)

    def certified(self, surface, now):
        """Return whether surface is certified at trusted time now."""
        if not (_valid_surface(surface) and _is_int(now)):
            return False
        if not self._monotonic(now):
            return False
        if self._terminal(surface):
            return False
        current = self._current(surface)
        if current is None or current.mode != "live":
            return False
        if (
            not (current.issued <= now < current.expires)
            or now < current.now
        ):
            return False
        if not _sufficient(current.cases, surface):
            return False
        cert = self._cert.get(surface)
        if cert is None or cert.target_seq != current.seq:
            return False
        if cert.actor == current.actor:
            return False
        if not (current.issued <= cert.now < current.expires):
            return False
        if cert.now < current.now:
            return False
        return True

    @classmethod
    def replay(cls, events, review_cb):
        """Revalidate an event tuple in order. Trusted time and callback."""
        if not isinstance(events, tuple):
            raise ValueError("events must be a tuple")
        registry = cls()
        for index, event in enumerate(events):
            if type(event) is not Event:
                raise ValueError("event exact type mismatch")
            if not _is_int(event.seq) or not _is_int(event.now):
                raise ValueError("event seq or now not int")
            if event.seq != index + 1:
                raise ValueError("event sequence mismatch")
            kind = event.kind
            if kind == "submit":
                recorded = registry.submit(
                    event.surface,
                    event.actor,
                    event.mode,
                    event.cases,
                    event.proof_id,
                    event.issued,
                    event.expires,
                    event.now,
                )
            elif kind == "review":
                recorded = registry.review(
                    event.surface,
                    event.target_seq,
                    event.actor,
                    review_cb,
                    event.now,
                )
            elif kind == "revoke":
                recorded = registry.revoke(
                    event.surface,
                    event.actor,
                    event.now,
                )
            elif kind == "block":
                recorded = registry.block(
                    event.surface,
                    event.actor,
                    event.now,
                )
            else:
                raise ValueError("unknown event kind")
            if recorded != event:
                raise ValueError("event mismatch")
        return registry
