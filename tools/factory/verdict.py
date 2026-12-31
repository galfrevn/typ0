from dataclasses import dataclass
from typing import Optional

from . import trees
from .evaluator import evaluate, _verify
from tools.learning.commands import register


@dataclass(frozen=True)
class Result:
    outcome: str
    identity: Optional[tuple]
    reason: str


def _ok(reader, pin):
    try:
        return _verify(reader, pin) == pin
    except Exception:
        return False


def _to_map(snapshot):
    if type(snapshot) is not tuple:
        return None
    out = {}
    for it in snapshot:
        if type(it) is not tuple or len(it) != 2 or type(it[0]) is not str or type(it[1]) is not bytes:
            return None
        out[it[0]] = it[1]
    if len(out) != len(snapshot) or tuple(sorted(out.items())) != snapshot:
        return None
    return out


def _twice(fn, data, reader, pin):
    try:
        a = fn(data)
        if not _ok(reader, pin):
            return None
        b = fn(data)
        if not _ok(reader, pin):
            return None
    except Exception:
        return None
    if type(a) is not bool or type(b) is not bool or a != b:
        return None
    return a


def _reg(value, fields, reader, pin, twice=False):
    got = []
    for _ in range(2 if twice else 1):
        try:
            r = register(value, *fields)
        except Exception:
            return None
        if not _ok(reader, pin) or type(r) is not tuple or len(r) != 2:
            return None
        got.append(r)
    if twice and got[0] != got[1]:
        return None
    return got[0]


def _calls_eq(a, b):
    return len(a) == len(b) and all(
        x[0] == y[0] and type(x[1]) is type(y[1]) and x[1] == y[1]
        for x, y in zip(a, b))


def _run(before, after, target, fields, reader, pin, service):
    calls, bad = [], [False]
    def guarded(content, ctx):
        v = service(content, ctx)
        calls.append((content, v))
        if not _ok(reader, pin):
            bad[0] = True
        return v
    fault, outcome = False, None
    try:
        outcome = evaluate(before, after, target, fields,
                           reader=reader, pin=pin, service=guarded)
    except Exception:
        fault = True
    if bad[0] or not _ok(reader, pin):
        return "reader", None
    if fault:
        return "evaluate", None
    return "ok", (outcome, tuple(calls))


def _inputs(build, new_feature, target, fields, pin, reader, service, predicate):
    if not isinstance(build, trees.Build):
        return "build"
    if type(new_feature) is not bool:
        return "mode"
    if type(target) is not str:
        return "target"
    if type(fields) is not tuple or len(fields) != 5:
        return "fields"
    if type(pin) is not bytes or len(pin) != 32:
        return "pin"
    if not callable(reader) or not callable(service) or not callable(predicate):
        return "callback"
    return None


def verify(base, build, target, fields, predicate, *, reader, pin, service, new_feature):
    def res(outcome, identity=None, reason=""):
        if not _ok(reader, pin):
            return Result("indeterminate", None, "reader")
        return Result(outcome, identity if outcome == "success" else None, reason)
    err = _inputs(build, new_feature, target, fields, pin, reader, service, predicate)
    if err:
        return res("indeterminate", reason=err)
    before = _to_map(base)
    if before is None:
        return res("indeterminate", reason="base")
    try:
        if trees.check(build, build.identity, build.identity) is not True:
            return res("indeterminate", reason="identity")
        if trees._digest("base", base) != build.identity[4]:
            return res("indeterminate", reason="base_digest")
        after = _to_map(build.delivery)
    except Exception:
        return res("indeterminate", reason="identity")
    if after is None:
        return res("indeterminate", reason="delivery")
    try:
        if trees.reproduce(base, build) is not True:
            return res("indeterminate", reason="reproduce")
    except Exception:
        return res("indeterminate", reason="reproduce")
    if target not in before:
        return res("indeterminate", reason="target")
    if not _ok(reader, pin):
        return res("indeterminate", reason="reader")
    base_reg = _reg(before[target], fields, reader, pin)
    if base_reg is None:
        return res("indeterminate", reason="base_register")
    unchanged = base_reg[0] == "unchanged" and base_reg[1] is None
    valid_base = unchanged or (base_reg[0] == "proposed" and type(base_reg[1]) is bytes)
    if not valid_base:
        return res("indeterminate", reason="base_register")
    if new_feature and unchanged:
        return res("already_green", reason="base_contract")
    if not new_feature:
        b = _twice(predicate, before[target], reader, pin)
        if b is None:
            return res("indeterminate", reason="baseline_predicate")
        if b is True:
            return res("already_green" if unchanged else "indeterminate",
                       reason="base_contract" if unchanged else "baseline")
    runs = []
    for _ in range(2):
        if not _ok(reader, pin):
            return res("indeterminate", reason="reader")
        status, payload = _run(before, after, target, fields, reader, pin, service)
        if status != "ok":
            return res("indeterminate", reason=status)
        runs.append(payload)
    if runs[0][0] != runs[1][0] or not _calls_eq(runs[0][1], runs[1][1]):
        return res("indeterminate", reason="reproducibility")
    evaluated = runs[0][0]
    if evaluated not in ("passed", "failed"):
        return res("indeterminate", reason="evaluate")
    preservation = set(before) == set(after) and all(
        before[k] == after[k] for k in before if k != target)
    if evaluated == "failed":
        if not preservation:
            for _ in range(2):
                try:
                    h = service(before[target], {})
                except Exception:
                    return res("indeterminate", reason="baseline_service")
                if h is not True:
                    return res("indeterminate", reason="baseline_service")
                if not _ok(reader, pin):
                    return res("indeterminate", reason="reader")
            return res("regression_after_healthy_baseline", reason="preservation")
        if target not in after:
            return res("indeterminate", reason="target")
        cand = _twice(predicate, after[target], reader, pin)
        if cand is None:
            return res("indeterminate", reason="candidate_predicate")
        if cand is False:
            return res("reproducible_failure", reason="behavior")
        return res("reproducible_failure", reason="check")
    if target not in after:
        return res("indeterminate", reason="target")
    cand = _twice(predicate, after[target], reader, pin)
    if cand is None:
        return res("indeterminate", reason="candidate_predicate")
    if cand is False:
        return res("reproducible_failure", reason="behavior")
    cand_reg = _reg(after[target], fields, reader, pin, twice=True)
    if cand_reg is None:
        return res("indeterminate", reason="candidate_register")
    if cand_reg[0] == "unchanged" and cand_reg[1] is None:
        return res("success", identity=build.identity)
    if cand_reg[0] in ("proposed", "abstain"):
        return res("reproducible_failure", reason="behavior")
    return res("indeterminate", reason="candidate_register")
