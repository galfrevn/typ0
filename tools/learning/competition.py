"""Competition diagnosis and targeted live response for frozen versions.

Only evidence verified by host_verify(project, digest, reviewer) is trusted.
This module never changes permissions or promotes versions. Live actions
require exact host authorization through real Versions methods.
"""
import hashlib
import json

_MAX = 2**53
_STATUSES = frozenset(("ok", "failed", "timeout", "error"))


def _id(v):
    return type(v) is str and 0 < len(v) <= 128


def _uint(v):
    return type(v) is int and 0 <= v < _MAX


def _canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def _sha(text):
    return hashlib.sha256(text.encode("ascii")).hexdigest()


def _validate_side(side, cases, max_case_cost, cost_bound, env):
    if not isinstance(side, dict):
        raise ValueError("side")
    if not _id(side.get("version_id")) or not _id(side.get("status")):
        raise ValueError("identity")
    if side["status"] not in _STATUSES:
        raise ValueError("status")
    if type(side.get("preserved")) is not bool:
        raise ValueError("preserved")
    if not _uint(side.get("generation")) or side["generation"] < 1:
        raise ValueError("generation")
    for k, expected in env:
        if side.get(k) != expected:
            raise ValueError("environment")
    results = side.get("results")
    if not isinstance(results, dict) or set(results) != set(cases):
        raise ValueError("cases")
    total = 0
    fidelity = {}
    for case in cases:
        row = results[case]
        if not isinstance(row, dict):
            raise ValueError("result")
        if type(row.get("ok")) is not bool:
            raise ValueError("ok")
        cost = row.get("cost")
        fid = row.get("fidelity")
        if not _uint(cost) or cost > max_case_cost:
            raise ValueError("cost")
        if type(fid) is not int or not 0 <= fid <= 100:
            raise ValueError("fidelity")
        total += cost
        fidelity[case] = fid
    if total > cost_bound:
        raise ValueError("bound")
    return {
        "version_id": side["version_id"],
        "status": side["status"],
        "preserved": side["preserved"],
        "generation": side["generation"],
        "total_cost": total,
        "all_ok": all(results[c]["ok"] for c in cases),
        "min_fidelity": min(fidelity.values()),
        "fidelity": fidelity,
    }


def _evaluate(evidence, project, host_verify):
    base = {"verified": False, "critical": False, "action": "none",
            "reason": "unverified", "reasons": []}
    if not isinstance(evidence, dict):
        return base
    try:
        frozen_text = _canon(evidence)
        frozen = json.loads(frozen_text)
    except (TypeError, ValueError):
        return base
    evidence_digest = _sha(frozen_text)
    base["evidence_digest"] = evidence_digest
    if frozen.get("project_id") != project:
        base["reason"] = "project_mismatch"
        return base
    reviewer = frozen.get("reviewer")
    proposer = frozen.get("proposer")
    if not _id(reviewer) or not _id(proposer) or reviewer == proposer:
        return base
    if not callable(host_verify):
        return base
    try:
        hv = host_verify(project, evidence_digest, reviewer)
    except Exception:
        hv = False
    if hv is not True:
        base["reason"] = "host_unverified"
        return base
    env_keys = (
        "project_schema", "permissions_digest", "verifier_digest",
        "harness_digest", "environment_digest",
    )
    env = []
    for key in env_keys:
        value = frozen.get(key)
        if not _id(value):
            return base
        env.append((key, value))
    cases = frozen.get("cases")
    if (not isinstance(cases, list) or not cases
            or any(not _id(c) for c in cases)
            or len(set(cases)) != len(cases)):
        return base
    max_case_cost = frozen.get("max_case_cost")
    cost_bound = frozen.get("cost_bound")
    if not _uint(max_case_cost) or not _uint(cost_bound):
        return base
    try:
        incumbent = _validate_side(frozen.get("incumbent"), cases,
                                    max_case_cost, cost_bound, env)
        candidate = _validate_side(frozen.get("candidate"), cases,
                                    max_case_cost, cost_bound, env)
    except ValueError:
        return base
    if incumbent["version_id"] == candidate["version_id"]:
        base["reason"] = "not_distinct"
        return base
    active_version = frozen.get("active_version_id")
    active_generation = frozen.get("active_generation")
    if (not _id(active_version) or not _uint(active_generation)
            or active_generation < 1):
        return base
    base.update({
        "verified": True,
        "reason": "validated",
        "active_version_id": active_version,
        "active_generation": active_generation,
        "candidate_version_id": candidate["version_id"],
        "candidate_generation": candidate["generation"],
        "incumbent_version_id": incumbent["version_id"],
        "totals": {"incumbent": incumbent["total_cost"],
                   "candidate": candidate["total_cost"]},
        "min_fidelity": {"incumbent": incumbent["min_fidelity"],
                         "candidate": candidate["min_fidelity"]},
    })
    if (incumbent["status"] != "ok" or not incumbent["preserved"]
            or not incumbent["all_ok"]):
        base["reason"] = "invalid_incumbent"
        return base
    reasons = []
    critical = False
    if candidate["status"] != "ok":
        critical = True
        reasons.append("status")
    if not candidate["preserved"]:
        critical = True
        reasons.append("preserved")
    if not candidate["all_ok"]:
        critical = True
        reasons.append("case_failure")
    if candidate["total_cost"] > incumbent["total_cost"]:
        critical = True
        reasons.append("cost")
    if candidate["min_fidelity"] < incumbent["min_fidelity"]:
        critical = True
        reasons.append("fidelity")
    for case in cases:
        if candidate["fidelity"][case] < incumbent["fidelity"][case]:
            critical = True
            reasons.append("case_fidelity:" + case)
            break
    base["reasons"] = reasons
    base["critical"] = critical
    if critical:
        base["action"] = "rollback_or_hold"
        base["reason"] = "critical_regression"
    return base


def respond(versions, evidence, host_verify, auth, actor, exp):
    """Reevaluate evidence and take at most one host authorized live action."""
    out = {"action": "none", "reason": "not_applicable",
           "recommend_suspension": False}
    if (not callable(host_verify) or not callable(auth)
            or not _id(actor) or not _uint(exp)):
        return out
    try:
        project = versions.project_id
        rollback = versions.rollback
    except Exception:
        out["reason"] = "invalid_versions"
        return out
    if not _id(project) or not callable(rollback):
        out["reason"] = "invalid_versions"
        return out
    if not isinstance(evidence, dict):
        out["reason"] = "invalid_evidence"
        return out
    if evidence.get("project_id") != project:
        out["reason"] = "project_mismatch"
        return out
    report = _evaluate(evidence, project, host_verify)
    out["verified"] = report.get("verified", False)
    out["evidence_digest"] = report.get("evidence_digest")
    if report.get("verified") is not True:
        out["reason"] = report.get("reason", "unverified")
        return out
    if report.get("critical") is not True:
        out["reason"] = "no_regression"
        return out
    out["reasons"] = report.get("reasons", [])
    out["recommend_suspension"] = True
    if report.get("active_version_id") != report.get("candidate_version_id"):
        out["reason"] = "candidate_not_active"
        return out
    if report.get("active_generation") != report.get("candidate_generation"):
        out["reason"] = "generation_mismatch"
        return out
    candidate = report["candidate_version_id"]
    generation = report["active_generation"]
    incumbent = report.get("incumbent_version_id")
    digest = report["evidence_digest"]
    old_reason = "no_rollback_target"
    if _id(incumbent) and incumbent != candidate:
        binding = _sha(_canon({
            "purpose": "rollback",
            "project": project,
            "evidence_digest": digest,
            "candidate": candidate,
            "incumbent": incumbent,
            "generation": generation,
            "actor": actor,
            "exp": exp,
        }))
        try:
            authorized = auth("rollback", binding, actor, exp)
        except Exception:
            authorized = False
        if authorized is not True:
            old_reason = "host_denied"
        else:
            try:
                new_generation = rollback(incumbent, generation, actor, exp,
                                          expected_active=candidate)
            except PermissionError:
                old_reason = "rollback_denied"
            except Exception:
                old_reason = "rollback_failed"
            else:
                return {
                    "action": "rollback",
                    "generation": new_generation,
                    "incumbent": incumbent,
                    "candidate": candidate,
                    "evidence_digest": digest,
                    "reasons": report.get("reasons", []),
                    "verified": True,
                    "recommend_suspension": False,
                }
    bind_s = _sha(_canon({
        "purpose": "suspend",
        "project": project,
        "evidence_digest": digest,
        "candidate": candidate,
        "incumbent": incumbent,
        "generation": generation,
        "actor": actor,
        "exp": exp,
    }))
    try:
        susp_ok = auth("suspend", bind_s, actor, exp)
    except Exception:
        susp_ok = False
    if susp_ok is not True:
        out["reason"] = old_reason
        return out
    suspend = getattr(versions, "suspend", None)
    if not callable(suspend):
        out["reason"] = old_reason
        return out
    try:
        result = suspend(candidate, actor, exp,
                         expected_generation=generation)
    except Exception:
        out["reason"] = old_reason
        return out
    if result is not True:
        out["reason"] = old_reason
        return out
    return {
        "action": "suspend",
        "generation": generation,
        "candidate": candidate,
        "incumbent": incumbent,
        "evidence_digest": digest,
        "reasons": report.get("reasons", []),
        "verified": True,
        "recommend_suspension": False,
    }


def evaluate(evidence, project, host_verify):
    """Return a pure competition report after host verification."""
    return _evaluate(evidence, project, host_verify)
