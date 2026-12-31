"""Validate candidate evidence against a new, independently observed snapshot.

Invariants:
    - Invalid input, cycles, missing links and duplicate ids fail closed.
    - Revocation vetoes every action and empties surviving evidence.
    - Epoch or policy drift forces full validation.
    - Partial or untrusted traces force full validation.
    - Drift or dependency failure invalidates dependents transitively.
    - Independent evidence survives unrelated changes.
    - A rebased combined tree always needs verification.
    - No assessment grants publication.
"""

from dataclasses import dataclass
from graphlib import CycleError, TopologicalSorter
from types import MappingProxyType
from typing import Mapping

from . import protocol


def _check(ok, code="invalid"):
    if not ok:
        raise protocol.ProtocolError(code)


def _freeze(values, paths=False):
    _check(type(values) in (dict, MappingProxyType))
    _check(len(values) <= 4096, "limit")
    for key, fingerprint in values.items():
        if paths:
            _check(type(key) is str and len(key) <= 512 and key.isprintable()
                   and "\\" not in key and ":" not in key
                   and all(part not in ("", ".", "..") for part in key.split("/")))
        else:
            _check(protocol._id(key))
        _check(protocol._id(fingerprint))
    return MappingProxyType(dict(values))


@dataclass(frozen=True)
class Snapshot:
    """The host records actual inputs and observed outputs in separate namespaces."""
    project_id: str
    candidate_id: str
    base_tree: str
    selection: str
    tree: str
    policy_ref: str
    epoch: int
    verifier_ref: str
    environment_ref: str
    reads: Mapping[str, str]
    writes: Mapping[str, str]
    versions: Mapping[str, str]
    assumptions: Mapping[str, str]
    trace: str

    def __post_init__(self):
        _check(all(map(protocol._id, (self.project_id, self.candidate_id, self.base_tree,
                                      self.selection, self.tree, self.policy_ref,
                                      self.verifier_ref, self.environment_ref))))
        _check(protocol._positive(self.epoch))
        _check(self.trace in ("complete", "partial", "untrusted"))
        for key in ("reads", "writes", "versions", "assumptions"):
            object.__setattr__(self, key, _freeze(getattr(self, key), key in ("reads", "writes")))


@dataclass(frozen=True)
class Evidence:
    evidence_id: str
    observed: Snapshot
    depends_on: tuple = ()

    def __post_init__(self):
        _check(protocol._id(self.evidence_id) and type(self.observed) is Snapshot)
        _check(type(self.depends_on) in (tuple, list) and len(self.depends_on) <= 128)
        _check(all(map(protocol._id, self.depends_on)))
        _check(len(self.depends_on) == len(set(self.depends_on)))
        object.__setattr__(self, "depends_on", tuple(self.depends_on))


@dataclass(frozen=True)
class Assessment:
    surviving: frozenset
    reasons: Mapping[str, str]
    needs_full_validation: bool
    combined_tree_needs_verification: bool
    revoked: bool


def _ordered(records, snapshot):
    _check(type(records) in (list, tuple))
    _check(0 < len(records) <= 4096, "limit")
    index = {}
    count = 0
    for record in records:
        _check(type(record) is Evidence)
        before = record.observed
        _check(before.project_id == snapshot.project_id and before.candidate_id == snapshot.candidate_id,
               "scope")
        _check(record.evidence_id not in index, "conflict")
        count += (len(record.depends_on) + len(before.reads) + len(before.writes)
                  + len(before.versions) + len(before.assumptions))
        _check(count <= 65536, "limit")
        index[record.evidence_id] = record
    graph = TopologicalSorter()
    for key, record in index.items():
        _check(all(parent in index for parent in record.depends_on), "gap")
        graph.add(key, *record.depends_on)
    try:
        return tuple(index[key] for key in graph.static_order())
    except CycleError:
        raise protocol.ProtocolError("conflict") from None


def _drift(before, current):
    for name in ("verifier_ref", "environment_ref"):
        if getattr(before, name) != getattr(current, name):
            return name
    for name in ("versions", "assumptions"):
        actual = getattr(current, name)
        expected = getattr(before, name)
        if any(actual.get(k) != v for k, v in expected.items()):
            return name
    for name in ("reads", "writes"):
        actual = getattr(current, name)
        expected = getattr(before, name)
        if any(actual.get(k) != v for k, v in expected.items()):
            return name
    return None


def evaluate(records, snapshot, *, revoked):
    """Return reusable observations only. No assessment grants an action."""
    _check(type(snapshot) is Snapshot and type(revoked) is bool)
    ordered = _ordered(records, snapshot)
    if revoked:
        block = "revoked"
    elif any(r.observed.epoch != snapshot.epoch or r.observed.policy_ref != snapshot.policy_ref
             for r in ordered):
        block = "authority"
    elif snapshot.trace != "complete" or any(r.observed.trace != "complete" or not r.observed.reads
                                            for r in ordered):
        block = "trace"
    else:
        block = None
    reasons = {}
    surviving = set()
    recheck = False
    for record in ordered:
        before = record.observed
        if (before.base_tree != snapshot.base_tree or before.selection != snapshot.selection
                or before.tree != snapshot.tree or before.writes.keys() != snapshot.writes.keys()):
            recheck = True
        why = block
        if not why:
            why = "dependency" if any(k in reasons for k in record.depends_on) else _drift(before, snapshot)
        if why:
            reasons[record.evidence_id] = why
        else:
            surviving.add(record.evidence_id)
    return Assessment(frozenset(surviving), MappingProxyType(reasons), bool(block),
                      recheck or bool(reasons), revoked)