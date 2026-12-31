import hashlib
from collections import namedtuple

import tools.learning.synthesis as synthesis

ADAPTER_VERSION = synthesis.ADAPTER_VERSION
__all__ = ["Witness", "witness", "apply_chosen"]

Witness = namedtuple(
    "Witness",
    (
        "fields",
        "sig",
        "supported_kinds",
        "all_kinds",
        "project",
        "version",
        "suite",
        "source_digest",
        "actor",
    ),
)


def _abstain(reason):
    return ("abstain", None, {"reason": reason})


def _st(store):
    if type(store) is not synthesis._Trained:
        raise ValueError("rejected")
    state = store._state
    if type(state) is not tuple or len(state) != 5:
        raise ValueError("rejected")
    project, version, digest, binds, hyps = state
    if not synthesis._id_ok(project):
        raise ValueError("rejected")
    if type(version) is not str or version != ADAPTER_VERSION:
        raise ValueError("rejected")
    if type(digest) is not bytes or len(digest) != 32:
        raise ValueError("rejected")
    if type(binds) is not tuple or len(binds) < 3:
        raise ValueError("rejected")
    if type(hyps) is not tuple or not (0 < len(hyps) <= 3):
        raise ValueError("rejected")
    seen = set()
    for bind in binds:
        synthesis._bind_valid(bind)
        if bind[0] in seen or bind[2][0] != project:
            raise ValueError("rejected")
        seen.add(bind[0])
    kinds = set()
    for hyp in hyps:
        synthesis._h_valid(hyp)
        if hyp[0] in kinds:
            raise ValueError("rejected")
        kinds.add(hyp[0])
    return state


def _flat(hyp):
    kind, tuples, _ = hyp
    if kind in ("strict", "parts"):
        return tuples
    return tuple((c, v, p, s) for (s, c, v, p) in tuples)


def _live_apply(state, hyp, capture, actor, source, fields, sig, digest):
    single = synthesis._Trained(
        (state[0], state[1], state[2], state[3], (hyp,))
    )
    outcome, body, prov = synthesis.apply(
        single, capture, actor, source, fields, sig, digest
    )
    if outcome not in ("proposed", "unchanged"):
        raise ValueError("rejected")
    return outcome, body, prov


def witness(store, capture, actor, source, name, desc, digest):
    try:
        state = _st(store)
        if type(digest) is not bytes or len(digest) != 32:
            return None
        if digest != state[2]:
            return None
        if type(source) is not bytes or len(source) > 65536:
            return None
        if not synthesis._id_ok(actor) or not synthesis._id_ok(name):
            return None
        if type(desc) is not str or not (1 <= len(desc) <= 80):
            return None
        if "|" in desc or not all(32 <= ord(ch) < 127 for ch in desc):
            return None
        if "|" in name or not all(32 <= ord(ch) < 127 for ch in name):
            return None

        hyps = state[4]
        candidates = set()
        for hyp in hyps:
            for item in _flat(hyp):
                candidates.add(item)
        ordered = sorted(
            candidates, key=lambda item: (item[2], item[0], item[1], item[3])
        )
        all_kinds = tuple(sorted(hyp[0] for hyp in hyps))
        source_digest = hashlib.sha256(source).digest()

        for item in ordered:
            cat, vis, pos, sig = item
            supported = []
            for hyp in hyps:
                if synthesis._matches(hyp, cat, vis, pos, sig):
                    supported.append(hyp)
            if not supported or len(supported) == len(hyps):
                continue
            fields = (name, cat, desc, vis, pos)
            for hyp in supported:
                try:
                    _live_apply(
                        state, hyp, capture, actor, source, fields, sig, digest
                    )
                except Exception:
                    return None
            try:
                if _st(store) != state:
                    return None
                if hashlib.sha256(source).digest() != source_digest:
                    return None
            except Exception:
                return None
            supported_kinds = tuple(sorted(hyp[0] for hyp in supported))
            return Witness(
                fields,
                sig,
                supported_kinds,
                all_kinds,
                state[0],
                state[1],
                digest.hex(),
                source_digest,
                actor,
            )
        return None
    except Exception:
        return None


def apply_chosen(
    store,
    capture,
    actor,
    source,
    fields,
    sig,
    digest,
    *,
    oracle,
    authorize,
):
    try:
        state = _st(store)
    except Exception:
        return _abstain("bad_store")

    project, version, store_digest, binds, hyps = state
    if not callable(oracle) or not callable(authorize):
        return _abstain("not_callable")

    try:
        name, cat, desc, vis, pos = synthesis._field_ok(fields, True)
    except Exception:
        return _abstain("bad_fields")
    if pos is None:
        return _abstain("no_position")
    if "|" in name or not all(32 <= ord(ch) < 127 for ch in name):
        return _abstain("bad_fields")

    if type(sig) is not bool or type(source) is not bytes or len(source) > 65536:
        return _abstain("bad_fields")
    if type(digest) is not bytes or len(digest) != 32:
        return _abstain("bad_digest")
    if digest != store_digest:
        return _abstain("bad_digest")
    if not synthesis._id_ok(actor):
        return _abstain("bad_actor")

    try:
        supported = []
        for hyp in hyps:
            if synthesis._matches(hyp, cat, vis, pos, sig):
                supported.append(hyp)
    except Exception:
        return _abstain("bad_store")

    if not supported:
        return _abstain("unsupported")
    if len(supported) == len(hyps):
        try:
            return synthesis.apply(
                store, capture, actor, source, fields, sig, digest
            )
        except Exception:
            return _abstain("apply_exception")

    fields_tuple = (name, cat, desc, vis, pos)
    for hyp in supported:
        try:
            _live_apply(
                state, hyp, capture, actor, source, fields_tuple, sig, digest
            )
        except Exception:
            return _abstain("witness_rejected")

    try:
        supported_kinds = tuple(sorted(hyp[0] for hyp in supported))
        all_kinds = tuple(sorted(hyp[0] for hyp in hyps))
        source_digest = hashlib.sha256(source).digest()
        if _st(store) != state:
            return _abstain("stale")
        if hashlib.sha256(source).digest() != source_digest:
            return _abstain("stale")
        candidate = Witness(
            fields_tuple,
            sig,
            supported_kinds,
            all_kinds,
            project,
            version,
            digest.hex(),
            source_digest,
            actor,
        )
    except Exception:
        return _abstain("bad_store")

    try:
        decision = oracle(candidate)
    except Exception:
        return _abstain("oracle_exception")
    if type(decision) is not tuple or len(decision) != 4:
        return _abstain("bad_decision")

    chosen_kind, reviewer, evidence, origin = decision
    if origin not in ("contract", "history", "scenario"):
        return _abstain("bad_origin")
    if type(chosen_kind) is not str or chosen_kind not in supported_kinds:
        return _abstain("rejected")
    if type(reviewer) is not str or not reviewer or reviewer.strip() == "":
        return _abstain("bad_reviewer")
    if reviewer == actor:
        return _abstain("bad_reviewer")
    if type(evidence) is not str or not evidence or evidence.strip() == "":
        return _abstain("rejected")
    if not synthesis._id_ok(evidence):
        return _abstain("rejected")

    training_ids = set()
    for bind in binds:
        training_ids.add(bind[0])
        training_ids.add(bind[1])
    if evidence in training_ids:
        return _abstain("evidence_is_training")

    try:
        allowed = authorize(candidate, decision)
    except Exception:
        return _abstain("authorize_exception")
    if allowed is not True:
        return _abstain("not_authorized")

    chosen = None
    for hyp in supported:
        if hyp[0] == chosen_kind:
            chosen = hyp
            break
    if chosen is None:
        return _abstain("no_chosen")

    try:
        if _st(store) != state:
            return _abstain("stale")
        if hashlib.sha256(source).digest() != source_digest:
            return _abstain("stale")
    except Exception:
        return _abstain("stale")

    try:
        outcome, body, prov = _live_apply(
            state,
            chosen,
            capture,
            actor,
            source,
            fields_tuple,
            sig,
            digest,
        )
    except Exception:
        return _abstain("recheck_rejected")

    prov = dict(prov)
    prov["evidence_id"] = evidence
    return outcome, body, prov
