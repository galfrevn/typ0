"""Trusted in-memory provisional preparation without execution or publication."""
import hashlib
import json
from collections import deque
from collections.abc import Mapping

from . import protocol
from .evidence import Snapshot, evaluate


def _fail(code="invalid"):
    raise protocol.ProtocolError(code)


def _check(ok, code="invalid"):
    if not ok:
        _fail(code)


def _nonneg(value):
    return type(value) is int and value >= 0


def _pairs(mapping):
    return tuple(sorted(mapping.items()))


def _signature(snapshot):
    payload = {
        "project": snapshot.project_id,
        "candidate": snapshot.candidate_id,
        "base_tree": snapshot.base_tree,
        "selection": snapshot.selection,
        "tree": snapshot.tree,
        "policy": snapshot.policy_ref,
        "epoch": snapshot.epoch,
        "verifier": snapshot.verifier_ref,
        "environment": snapshot.environment_ref,
        "trace": snapshot.trace,
        "reads": _pairs(snapshot.reads),
        "writes": _pairs(snapshot.writes),
        "versions": _pairs(snapshot.versions),
        "assumptions": _pairs(snapshot.assumptions),
    }
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("ascii")
    return hashlib.sha256(raw).hexdigest()


def _clean_intent(intent):
    if not isinstance(intent, Mapping):
        return None
    if intent.get("structured") is not True:
        return None
    kind = intent.get("kind")
    if type(kind) is not str:
        return None
    if not kind or not kind.isprintable():
        return None
    if not protocol._id(kind):
        return None
    if kind == "tool_end":
        return None
    return {"structured": True, "kind": kind}


def _valid_intent(intent, signal):
    if intent is None:
        return signal is not None
    return _clean_intent(intent) is not None


def _clean_signal(signal):
    if not isinstance(signal, Mapping):
        return None
    if signal.get("reliable") is not True:
        return None
    if signal.get("stable") is not True:
        return None
    signature = signal.get("signature")
    if type(signature) is not str:
        return None
    cleaned = {
        "reliable": True,
        "stable": True,
        "signature": signature,
    }
    if "kind" in signal:
        kind = signal.get("kind")
        if type(kind) is not str:
            return None
        if not kind or not kind.isprintable():
            return None
        if not protocol._id(kind):
            return None
        if kind == "tool_end":
            return None
        cleaned["kind"] = kind
    return cleaned


def _valid_signal(signal, snapshot):
    if signal is None:
        return True
    cleaned = _clean_signal(signal)
    if cleaned is None:
        return False
    return cleaned["signature"] == _signature(snapshot)


class Proposal:
    __slots__ = (
        "proposal_id",
        "created",
        "fallback",
        "reason",
        "signature",
        "snapshot",
        "reads",
        "assumptions",
        "effects",
        "depends_on",
        "evidence_ids",
        "cpu_ns",
        "wall_ns",
        "invalidated",
        "used",
        "intent",
        "signal",
    )

    def __init__(self, **attrs):
        for name in self.__slots__:
            default = False if name in ("invalidated", "used") else None
            setattr(self, name, attrs.get(name, default))


class SpeculationTracker:
    def __init__(self, authorize, *, max_active=256, max_history=64):
        _check(callable(authorize))
        _check(_nonneg(max_active) and max_active > 0)
        _check(_nonneg(max_history))
        self._authorize = authorize
        self.signature = None
        self.active = {}
        self._history = deque(maxlen=max_history)
        self.discarded_cpu_ns = 0
        self.discarded_wall_ns = 0
        self.saved_latency_ns = 0
        self.lost_latency_ns = 0
        self._sequence = 0
        self._max_active = max_active
        self._max_history = max_history

    @property
    def history(self):
        return list(self._history)

    def _archive(self, proposal_id, reason):
        proposal = self.active.pop(proposal_id)
        proposal.invalidated = True
        self.discarded_cpu_ns += proposal.cpu_ns
        self.discarded_wall_ns += proposal.wall_ns
        if self._max_history:
            self._history.append({"proposal_id": proposal_id, "reason": reason})

    def _invalidate_active(self, reason):
        ids = tuple(sorted(self.active))
        for proposal_id in ids:
            self._archive(proposal_id, reason)
        return ids

    def _descendant_ids(self, root_id):
        ids = set()
        if root_id in self.active:
            ids.add(root_id)
        for proposal_id, proposal in self.active.items():
            if root_id in proposal.depends_on:
                ids.add(proposal_id)
        return ids

    def _invalidate_descendants(self, root_id, reason):
        ids = tuple(sorted(self._descendant_ids(root_id)))
        for proposal_id in ids:
            if proposal_id in self.active:
                self._archive(proposal_id, reason)
        return ids

    def signature_changed(self, snapshot):
        _check(type(snapshot) is Snapshot)
        signature = _signature(snapshot)
        if self.signature == signature:
            return ()
        invalidated = self._invalidate_active("signature")
        self.signature = signature
        return invalidated

    def prepare(
        self,
        snapshot,
        intent=None,
        signal=None,
        *,
        evidence_records=(),
        revoked=False,
        parent_ids=(),
        cpu_ns=0,
        wall_ns=0,
    ):
        _check(type(snapshot) is Snapshot and type(revoked) is bool)
        _check(_nonneg(cpu_ns) and _nonneg(wall_ns))
        _check(type(evidence_records) in (list, tuple))
        _check(type(parent_ids) in (list, tuple))
        signature = _signature(snapshot)
        if self.signature != signature:
            self._invalidate_active("signature")
            self.signature = signature
        fallback = None
        surviving = frozenset()
        if evidence_records:
            assessment = evaluate(evidence_records, snapshot, revoked=revoked)
            if assessment.revoked:
                self._invalidate_active("revoked")
                _fail("revoked")
            if assessment.needs_full_validation or assessment.reasons:
                self._invalidate_active("evidence")
                fallback = fallback or "evidence"
            surviving = assessment.surviving
        elif revoked:
            self._invalidate_active("revoked")
            _fail("revoked")
        if any(proposal_id not in self.active for proposal_id in parent_ids):
            fallback = fallback or "gap"
        shape_ok = True
        if intent is None and signal is None:
            fallback = fallback or "absent"
            shape_ok = False
        elif not _valid_intent(intent, signal):
            fallback = fallback or "intent"
            shape_ok = False
        elif not _valid_signal(signal, snapshot):
            fallback = fallback or "signal"
            shape_ok = False
        clean_intent = None
        clean_signal = None
        if shape_ok:
            if intent is not None:
                clean_intent = _clean_intent(intent)
            if signal is not None:
                clean_signal = _clean_signal(signal)
            try:
                granted = self._authorize(snapshot, clean_intent, clean_signal)
            except protocol.ProtocolError:
                self._invalidate_active("authority")
                raise
            except Exception:
                granted = False
            if granted is not True:
                self._invalidate_active("authority")
                fallback = fallback or "authority"
        if snapshot.trace != "complete":
            fallback = fallback or "trace"
        if not snapshot.reads:
            fallback = fallback or "reads"
        deps = set(parent_ids)
        for proposal_id in parent_ids:
            if proposal_id in self.active:
                deps.update(self.active[proposal_id].depends_on)
        self._sequence += 1
        proposal_id = "p%d" % self._sequence
        common = dict(
            proposal_id=proposal_id,
            signature=signature,
            snapshot=snapshot,
            reads=_pairs(snapshot.reads),
            assumptions=_pairs(snapshot.assumptions),
            effects=_pairs(snapshot.writes),
            depends_on=tuple(sorted(deps)),
            evidence_ids=tuple(sorted(surviving)),
            cpu_ns=cpu_ns,
            wall_ns=wall_ns,
        )
        if fallback is not None:
            return Proposal(
                created=False,
                fallback=True,
                reason=fallback,
                **common,
            )
        if len(self.active) >= self._max_active:
            return Proposal(
                created=False,
                fallback=True,
                reason="capacity",
                **common,
            )
        proposal = Proposal(
            created=True,
            fallback=False,
            reason="ok",
            intent=clean_intent,
            signal=clean_signal,
            **common,
        )
        self.active[proposal_id] = proposal
        return proposal

    def record_measured_use(
        self,
        proposal_id,
        *,
        speculative_start_ns,
        speculative_end_ns,
        sequential_start_ns,
        sequential_end_ns,
    ):
        proposal = self.active.get(proposal_id)
        _check(proposal is not None and proposal.created, "conflict")
        values = (
            speculative_start_ns,
            speculative_end_ns,
            sequential_start_ns,
            sequential_end_ns,
        )
        _check(all(_nonneg(value) for value in values))
        _check(
            speculative_end_ns >= speculative_start_ns
            and sequential_end_ns >= sequential_start_ns
        )
        if proposal.signature != self.signature:
            self._archive(proposal_id, "stale")
            _fail("stale")
        if not _valid_intent(proposal.intent, proposal.signal):
            self._archive(proposal_id, "intent")
            _fail("intent")
        if not _valid_signal(proposal.signal, proposal.snapshot):
            self._archive(proposal_id, "signal")
            _fail("signal")
        try:
            granted = self._authorize(
                proposal.snapshot,
                proposal.intent,
                proposal.signal,
            )
        except protocol.ProtocolError as exc:
            reason = "authority"
            if exc.args and exc.args[0] == "revoked":
                reason = "revoked"
            self._invalidate_descendants(proposal_id, reason)
            raise
        except Exception:
            self._invalidate_descendants(proposal_id, "authority")
            _fail("authority")
        if granted is not True:
            self._invalidate_descendants(proposal_id, "authority")
            _fail("authority")
        self.active.pop(proposal_id)
        proposal.used = True
        speculative = speculative_end_ns - speculative_start_ns
        sequential = sequential_end_ns - sequential_start_ns
        saved = sequential - speculative
        if saved >= 0:
            self.saved_latency_ns += saved
        else:
            self.lost_latency_ns += -saved
        return saved
