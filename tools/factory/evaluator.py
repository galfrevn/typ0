import hashlib
from .scenarios import check


def _digest(verifier, tests):
    h = hashlib.sha256()
    for part in (verifier, tests):
        h.update(len(part).to_bytes(8, "big"))
        h.update(part)
    return h.digest()


def _verify(reader, pin):
    try:
        pair = reader()
        if not isinstance(pair, tuple) or len(pair) != 2:
            return None
        verifier, tests = pair
        if type(verifier) is not bytes or type(tests) is not bytes:
            return None
        if not verifier or not tests:
            return None
        d = _digest(verifier, tests)
        return d if d == pin else None
    except Exception:
        return None


def evaluate(before, after, target, fields, *, reader, pin, service):
    if type(before) is not dict or type(after) is not dict:
        return "indeterminate"
    if type(target) is not str:
        return "indeterminate"
    if type(fields) is not tuple or len(fields) != 5:
        return "indeterminate"
    if type(pin) is not bytes or len(pin) != 32:
        return "indeterminate"
    if set(before) != set(after):
        return "failed"
    for k in before:
        if type(before[k]) is not bytes or type(after[k]) is not bytes:
            return "indeterminate"
        if k != target and before[k] != after[k]:
            return "failed"
    if target not in before:
        return "failed"
    first = _verify(reader, pin)
    if first is None:
        return "indeterminate"
    try:
        base_ok = service(before[target], {})
    except Exception:
        return "indeterminate"
    if base_ok is not True:
        return "indeterminate"
    mid = _verify(reader, pin)
    if mid is None or mid != first:
        return "indeterminate"
    try:
        cand_ok = service(after[target], {})
    except Exception:
        return "indeterminate"
    if cand_ok is not True and cand_ok is not False:
        return "indeterminate"
    if cand_ok is False:
        return "failed"
    last = _verify(reader, pin)
    if last is None or last != first:
        return "indeterminate"
    if not check(before[target], after[target], *fields,
                 protected_before=first, protected_after=last):
        return "failed"
    return "passed"
