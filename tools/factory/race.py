"""Bounded local serial speculation experiment.

Trusted boundaries: caller-supplied authorize is live authority; trees.build,
trees.check and trees.reproduce are trusted V03; quick is an untrusted filter.
No model, network, shell, storage or publication.
"""
import time
from collections.abc import Mapping

from . import protocol
from .trees import MAX_HUNKS, build, check, reproduce

MAX_VARIANTS = 3
MAX_PATCHES = 256
MAX_BASE = 4096
MAX_PATHS = 4096


def _check(ok, code="invalid"):
    if not ok:
        raise protocol.ProtocolError(code)


def _nonneg(value):
    return type(value) is int and value >= 0


def _clock():
    return time.monotonic_ns(), time.process_time_ns()


def _stamp(entry, status, start_wall, start_cpu):
    wall, cpu = _clock()
    entry["status"] = status
    entry["wall_ns"] = max(0, wall - start_wall)
    entry["cpu_ns"] = max(0, cpu - start_cpu)


def _over_elapsed(start_wall, limit):
    if limit is None:
        return False
    wall, _ = _clock()
    return max(0, wall - start_wall) > limit


def _regressed_elapsed(start_wall, baseline):
    if baseline is None:
        return False
    wall, _ = _clock()
    return max(0, wall - start_wall) > baseline


def _normalize(variant):
    if isinstance(variant, Mapping):
        _check("paths" in variant and "hunks" in variant and "patches" in variant, "shape")
        paths = variant["paths"]
        hunks = variant["hunks"]
        patches = variant["patches"]
    else:
        _check(isinstance(variant, tuple) and len(variant) == 3, "shape")
        paths, hunks, patches = variant
    _check(isinstance(paths, frozenset) and len(paths) <= MAX_PATHS, "paths")
    _check(isinstance(hunks, tuple) and len(hunks) <= MAX_HUNKS, "hunks")
    _check(isinstance(patches, tuple) and len(patches) <= MAX_PATCHES, "patches")
    return paths, hunks, patches


def _exact(base, candidate, approved, verified):
    """Require both trusted V03 reproduce and check, with approved and verified."""
    reproduced = reproduce(base, candidate)
    checked = check(candidate, approved, verified)
    return reproduced is True and checked is True


def _attempt(base, paths, hunks, patches, *, head, destination, policy, verifier,
             quick, approved, verified):
    """Attempt one variant. quick is untrusted; exact V03 is trusted."""
    try:
        candidate = build(
            base,
            paths,
            hunks,
            patches,
            head=head,
            destination=destination,
            policy=policy,
            verifier=verifier,
        )
    except Exception:
        return "exception", None
    if quick is not None:
        try:
            if quick(candidate) is not True:
                return "rejected_quick", None
        except Exception:
            return "exception", None
    try:
        if not _exact(base, candidate, approved, verified):
            return "rejected_exact", None
    except Exception:
        return "exception", None
    return "eligible", candidate


def run(base, variants, *, head, destination, policy, verifier, authorize,
        quick=None, approved, verified, baseline_ns=None, max_wall_ns=None):
    """Run one serial bounded experiment.

    Only a candidate passing quick, both exact V03 reproduce and check, budget
    and regression gates, and final live authorize can be selected or exposed.
    Budget and regression are measured from function entry and include
    normalization and authorization time. Denied authority is fatal. Every
    attempt, including discarded and cancelled work, is accounted.
    """
    run_start_wall, run_start_cpu = _clock()

    _check(isinstance(base, tuple) and len(base) <= MAX_BASE, "base")
    _check(isinstance(variants, (list, tuple)), "variants")
    _check(1 <= len(variants) <= MAX_VARIANTS, "variants")
    _check(callable(authorize), "authority")
    _check(quick is None or callable(quick), "quick")
    _check(baseline_ns is None or _nonneg(baseline_ns), "baseline")
    _check(max_wall_ns is None or _nonneg(max_wall_ns), "limit")
    _check(isinstance(approved, tuple) and len(approved) == 10, "approved")
    _check(isinstance(verified, tuple) and len(verified) == 10, "verified")

    prepared = tuple(_normalize(v) for v in variants)
    entries = [
        {"index": i, "status": "pending", "wall_ns": 0, "cpu_ns": 0}
        for i in range(len(prepared))
    ]

    candidate = None
    candidate_index = None

    for i, (paths, hunks, patches) in enumerate(prepared):
        entry = entries[i]
        start_wall, start_cpu = _clock()
        status, built = _attempt(
            base,
            paths,
            hunks,
            patches,
            head=head,
            destination=destination,
            policy=policy,
            verifier=verifier,
            quick=quick,
            approved=approved,
            verified=verified,
        )
        _stamp(entry, status, start_wall, start_cpu)
        if status == "eligible":
            candidate = built
            candidate_index = i
            break
        if _over_elapsed(run_start_wall, max_wall_ns) or _regressed_elapsed(run_start_wall, baseline_ns):
            break

    for entry in entries:
        if entry["status"] == "pending":
            entry["status"] = "cancelled"

    pre_wall, pre_cpu = _clock()
    work_wall = max(0, pre_wall - run_start_wall)
    work_cpu = max(0, pre_cpu - run_start_cpu)
    budget_exceeded = max_wall_ns is not None and work_wall > max_wall_ns
    regressed = baseline_ns is not None and work_wall > baseline_ns

    enabled = False

    if candidate is not None:
        if budget_exceeded:
            entries[candidate_index]["status"] = "discarded_budget"
        elif regressed:
            entries[candidate_index]["status"] = "discarded_regression"
        else:
            auth_error = False
            allowed = None
            try:
                allowed = authorize(candidate)
            except Exception:
                auth_error = True
            post_wall, post_cpu = _clock()
            work_wall = max(0, post_wall - run_start_wall)
            work_cpu = max(0, post_cpu - run_start_cpu)
            budget_exceeded = max_wall_ns is not None and work_wall > max_wall_ns
            regressed = baseline_ns is not None and work_wall > baseline_ns
            if auth_error:
                entries[candidate_index]["status"] = "authority_error"
            elif allowed is True:
                if budget_exceeded:
                    entries[candidate_index]["status"] = "discarded_budget"
                elif regressed:
                    entries[candidate_index]["status"] = "discarded_regression"
                else:
                    entries[candidate_index]["status"] = "selected"
                    enabled = True
            else:
                entries[candidate_index]["status"] = "authority_denied"

    selected_index = candidate_index if enabled else None
    selected = candidate if enabled else None

    discarded_wall = sum(
        e["wall_ns"]
        for i, e in enumerate(entries)
        if not enabled or i != selected_index
    )
    discarded_cpu = sum(
        e["cpu_ns"]
        for i, e in enumerate(entries)
        if not enabled or i != selected_index
    )

    total_wall = work_wall
    total_cpu = work_cpu
    delta = None if baseline_ns is None else total_wall - baseline_ns

    result = {
        "selected": selected_index,
        "candidate": selected,
        "authority_validated": enabled,
        "enabled": enabled,
        "regressed": regressed,
        "budget_exceeded": budget_exceeded,
        "baseline_ns": baseline_ns,
        "delta_ns": delta,
        "total_wall_ns": total_wall,
        "total_cpu_ns": total_cpu,
        "discarded_wall_ns": discarded_wall,
        "discarded_cpu_ns": discarded_cpu,
        "variants": entries,
    }

    run_end_wall, run_end_cpu = _clock()
    result["external_wall_ns"] = max(0, run_end_wall - run_start_wall)
    result["external_cpu_ns"] = max(0, run_end_cpu - run_start_cpu)
    return result


run_experiment = run
