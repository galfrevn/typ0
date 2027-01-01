from tools.alpha.calibration import analyze

_KEYS = frozenset(("project", "ticket", "kind", "family", "changed",
                   "control_success", "candidate_success", "f0_success",
                   "control_nanousd", "candidate_nanousd", "f0_nanousd",
                   "control_ms", "candidate_ms", "subtasks", "no_inference",
                   "incidents"))
_KINDS = frozenset(("positive", "real_negative", "synthetic_negative"))
_NATURAL = frozenset(("positive", "real_negative"))
_INCIDENTS = frozenset(("out_of_scope", "stale", "silent_failure",
                        "improper_acceptance", "incompatible_execution",
                        "preservation_failure"))
_MAX_NS = (1 << 63) - 1
_FLOORS = (("positive", 120), ("real_negative", 120),
           ("synthetic_negative", 180), ("changed_natural", 40))


def _validate(rows):
    if type(rows) not in (list, tuple) or not rows:
        raise ValueError("rows must be a nonempty list or tuple")
    seen = set()
    for i, r in enumerate(rows):
        if type(r) is not dict or frozenset(r.keys()) != _KEYS:
            raise ValueError("row %d must have exactly the required keys" % i)
        p, t, k = r["project"], r["ticket"], r["kind"]
        if type(p) is not str or type(t) is not str:
            raise ValueError("project and ticket must be strings")
        if not p or not t or p != p.strip() or t != t.strip():
            raise ValueError("project and ticket must be canonical nonblank strings")
        if type(k) is not str or k not in _KINDS:
            raise ValueError("invalid kind")
        for key in ("family", "changed", "control_success",
                    "candidate_success", "f0_success"):
            if type(r[key]) is not bool:
                raise ValueError("boolean value required for %s" % key)
        for key in ("control_nanousd", "candidate_nanousd", "f0_nanousd"):
            v = r[key]
            if v is not None and (type(v) is not int or v < 0 or v > _MAX_NS):
                raise ValueError("cost must be a nonnegative integer or None")
        for key in ("control_ms", "candidate_ms"):
            if type(r[key]) is not int or r[key] <= 0 or r[key] > _MAX_NS:
                raise ValueError("latency must be a positive integer within bounds")
        for key in ("subtasks", "no_inference"):
            if type(r[key]) is not int or r[key] < 0 or r[key] > _MAX_NS:
                raise ValueError("subtask counts must be nonnegative integers within bounds")
        if r["no_inference"] > r["subtasks"]:
            raise ValueError("no_inference cannot exceed subtasks")
        if k != "positive" and (r["no_inference"] != 0 or r["subtasks"] != 0):
            raise ValueError("subtask counts must be zero on negatives")
        inc = r["incidents"]
        if type(inc) is not list:
            raise ValueError("incidents must be a list")
        for x in inc:
            if type(x) is not str or x not in _INCIDENTS:
                raise ValueError("incidents must be allowed strings")
        if len(set(inc)) != len(inc):
            raise ValueError("incidents must be unique")
        key = (p, t)
        if key in seen:
            raise ValueError("duplicate project and ticket")
        seen.add(key)


def _pair(rows, control_success, candidate_success,
          control_cost, candidate_cost):
    return [{"project": r["project"], "ticket": r["ticket"],
             "control_success": r[control_success],
             "candidate_success": r[candidate_success],
             "control_nanousd": r[control_cost],
             "candidate_nanousd": r[candidate_cost]} for r in rows]


def _an(rows, control_success, candidate_success, control_cost, candidate_cost):
    if not rows:
        return None
    return analyze(_pair(rows, control_success, candidate_success,
                         control_cost, candidate_cost))


def _missing(rows):
    return {k: sum(r[k] is None for r in rows)
            for k in ("control_nanousd", "candidate_nanousd", "f0_nanousd")}


def _simple(rows):
    def known(key):
        return sum(r[key] for r in rows if r[key] is not None)

    n = len(rows)
    return {
        "tickets": n, "projects": len({r["project"] for r in rows}),
        "control_success": sum(r["control_success"] for r in rows),
        "candidate_success": sum(r["candidate_success"] for r in rows),
        "f0_success": sum(r["f0_success"] for r in rows),
        "control_rate": None if not n else sum(r["control_success"] for r in rows) / n,
        "candidate_rate": None if not n else sum(r["candidate_success"] for r in rows) / n,
        "f0_rate": None if not n else sum(r["f0_success"] for r in rows) / n,
        "known_control_nanousd": known("control_nanousd"),
        "known_candidate_nanousd": known("candidate_nanousd"),
        "known_f0_nanousd": known("f0_nanousd"),
        "missing_control_records": sum(r["control_nanousd"] is None for r in rows),
        "missing_candidate_records": sum(r["candidate_nanousd"] is None for r in rows),
        "missing_f0_records": sum(r["f0_nanousd"] is None for r in rows)
    }


def _quality(a):
    if a is None:
        return None
    c, d = a["counts"], a["paired_discordance"]
    return {"tickets": c["records"], "projects": c["projects"],
            "control_success": c["control_success"],
            "candidate_success": c["candidate_success"],
            "control_rate": c["control_rate"],
            "candidate_rate": c["candidate_rate"],
            "success_delta": c["success_delta_candidate_minus_control"],
            "success_delta_ci95": a["bootstrap"]["success_delta_ci95"],
            "control_only_success": d["control_only_success"],
            "candidate_only_success": d["candidate_only_success"],
            "discordant_total": d["discordant_total"]}


def _saving(a):
    if a is None:
        return None
    c, b = a["counts"], a["bootstrap"]
    return {"control_nanousd": c["control_total_nanousd"],
            "candidate_nanousd": c["candidate_total_nanousd"],
            "control_cost_per_success_nanousd": c["control_cost_per_success_nanousd"],
            "candidate_cost_per_success_nanousd": c["candidate_cost_per_success_nanousd"],
            "relative_savings_per_success": c["relative_savings_per_success"],
            "relative_savings_ci95": b["relative_savings_ci95"],
            "defined_savings_draws": b["defined_savings_draws"],
            "undefined_savings_draws": b["undefined_savings_draws"],
            "missing_control_records": c["missing_control_cost_records"],
            "missing_candidate_records": c["missing_candidate_cost_records"]}


def _sensitivity(a):
    if a is None:
        return None
    return {"leave_one_project_out": a["leave_one_project_out"],
            "leave_one_ticket_out": a["leave_one_ticket_out"]}


def _ratio_undefined(a):
    if a is None:
        return True
    c = a["counts"]
    return any(c[k] is None for k in (
        "control_cost_per_success_nanousd", "candidate_cost_per_success_nanousd",
        "relative_savings_per_success"))


def _draw_undefined(a):
    if a is None:
        return True
    b = a["bootstrap"]
    keys = ("undefined_savings_draws", "missing_cost_draws",
            "zero_control_success_draws", "zero_candidate_success_draws",
            "both_arm_no_success_draws", "any_arm_no_success_draws",
            "zero_control_cost_draws")
    return any(b[k] > 0 for k in keys)


def _defined_savings(a):
    if a is None:
        return False
    c = a["counts"]
    cc, ac = c["control_total_nanousd"], c["candidate_total_nanousd"]
    cs, ca = c["control_success"], c["candidate_success"]
    return cc is not None and ac is not None and cc > 0 and cs > 0 and ca > 0


def _saving_positive(a):
    if not _defined_savings(a):
        return False
    c = a["counts"]
    return c["control_total_nanousd"] * c["candidate_success"] > \
        c["candidate_total_nanousd"] * c["control_success"]


def _saving_at_least_20(a):
    if not _defined_savings(a):
        return False
    c = a["counts"]
    return 5 * c["candidate_total_nanousd"] * c["control_success"] <= \
        4 * c["control_total_nanousd"] * c["candidate_success"]


def _coverage(rows):
    # Host invariant: no_inference is count of independently accepted, preserved
    # positive subtasks with no inference incl parameters even when whole ticket
    # incomplete; denominator all assigned positive subtasks. Do not filter by
    # candidate_success.
    pos = [r for r in rows if r["kind"] == "positive"]
    subtasks = sum(r["subtasks"] for r in pos)
    no_inf = sum(r["no_inference"] for r in pos)
    return {"positive_subtasks": subtasks, "without_inference": no_inf,
            "rate": None if subtasks == 0 else no_inf / subtasks,
            "met": subtasks > 0 and 10 * no_inf >= 3 * subtasks}


def _p95(values):
    n = len(values)
    if not n:
        return None
    rank = max(1, (95 * n + 99) // 100)
    return sorted(values)[rank - 1]


def _timing(rows):
    ctrl = _p95([r["control_ms"] for r in rows])
    cand = _p95([r["candidate_ms"] for r in rows])
    return {"control_p95_ms": ctrl, "candidate_p95_ms": cand,
            "growth_ratio": None if ctrl is None else (cand - ctrl) / ctrl,
            "met": ctrl is not None and cand is not None and 10 * cand <= 11 * ctrl}


def screen(rows, *, independent, frozen, adequate_precision):
    _validate(rows)
    guards = {}
    for name, value in (("independent", independent), ("frozen", frozen),
                        ("adequate_precision", adequate_precision)):
        guards[name] = {"valid": type(value) is bool, "affirmed": value is True}

    natural = [r for r in rows if r["kind"] in _NATURAL]
    family = [r for r in natural if r["family"]]
    changed = [r for r in natural if r["changed"]]
    synthetic = [r for r in rows if r["kind"] == "synthetic_negative"]

    nat_a = _an(natural, "control_success", "candidate_success",
                "control_nanousd", "candidate_nanousd")
    fam_a = _an(family, "control_success", "candidate_success",
                "control_nanousd", "candidate_nanousd")
    chg_a = _an(changed, "control_success", "candidate_success",
                "control_nanousd", "candidate_nanousd")
    f0_a = _an(natural, "f0_success", "candidate_success",
               "f0_nanousd", "candidate_nanousd")

    natural_projects = len({r["project"] for r in natural})
    family_projects = len({r["project"] for r in family})
    changed_projects = len({r["project"] for r in changed})
    missing_nat = _missing(natural)
    missing_syn = _missing(synthetic)
    costs_complete = (sum(missing_nat.values()) == 0 and
                      sum(missing_syn.values()) == 0)

    nat_ci = None if nat_a is None else nat_a["bootstrap"]["success_delta_ci95"]
    nat_s_ci = None if nat_a is None else nat_a["bootstrap"]["relative_savings_ci95"]
    fam_ci = None if fam_a is None else fam_a["bootstrap"]["success_delta_ci95"]
    fam_s_ci = None if fam_a is None else fam_a["bootstrap"]["relative_savings_ci95"]
    f0_ci = None if f0_a is None else f0_a["bootstrap"]["success_delta_ci95"]
    f0_s_ci = None if f0_a is None else f0_a["bootstrap"]["relative_savings_ci95"]
    intervals_missing = any(x is None for x in
                            (nat_ci, nat_s_ci, fam_ci, fam_s_ci, f0_ci, f0_s_ci))
    nat_interval_weak = nat_ci is not None and nat_ci[0] <= -0.02
    fam_interval_weak = fam_s_ci is not None and fam_s_ci[0] <= 0.0

    ratios_undefined = any(_ratio_undefined(a) for a in (nat_a, fam_a, f0_a))
    draws_undefined = any(_draw_undefined(a) for a in (nat_a, fam_a, f0_a))

    reasons = []
    for name, info in guards.items():
        if not info["valid"]:
            reasons.append(name + "_invalid")
        elif not info["affirmed"]:
            reasons.append(name + "_not_affirmed")
    if natural_projects < 6:
        reasons.append("fewer_than_6_independent_projects")
    if family_projects < 6:
        reasons.append("family_subset_fewer_than_6_projects")
    if not costs_complete:
        reasons.append("incomplete_costs")
    if ratios_undefined:
        reasons.append("undefined_ratios")
    if draws_undefined:
        reasons.append("undefined_draws")
    if intervals_missing:
        reasons.append("intervals_missing")
    if nat_interval_weak:
        reasons.append("paired_interval_too_wide_or_lower_not_above_minus_2pp")
    if fam_interval_weak:
        reasons.append("family_savings_interval_not_above_zero")

    cohort_counts = {
        "positive": sum(r["kind"] == "positive" for r in rows),
        "real_negative": sum(r["kind"] == "real_negative" for r in rows),
        "synthetic_negative": len(synthetic),
        "changed_natural": len(changed)}
    floors = {}
    for name, minimum in _FLOORS:
        observed = cohort_counts[name]
        floors[name] = {"observed": observed, "minimum": minimum,
                        "met": observed >= minimum}
    for name, info in floors.items():
        if not info["met"]:
            reasons.append("floor_unmet_" + name)
    exploratory = bool(reasons)

    incident_counts = {k: 0 for k in sorted(_INCIDENTS)}
    incident_tickets = 0
    for r in rows:
        if r["incidents"]:
            incident_tickets += 1
            for x in r["incidents"]:
                incident_counts[x] += 1
    suspended = incident_tickets > 0

    changed_by_project = {}
    for r in natural:
        p = r["project"]
        if p not in changed_by_project:
            changed_by_project[p] = {
                "tickets": 0, "control_success": 0, "candidate_success": 0,
                "control_rate": None, "candidate_rate": None, "success_delta": None}
    if chg_a is not None:
        for p, v in chg_a["per_project"].items():
            changed_by_project[p] = {
                "tickets": v["tickets"], "control_success": v["control_success"],
                "candidate_success": v["candidate_success"],
                "control_rate": v["control_rate"],
                "candidate_rate": v["candidate_rate"],
                "success_delta": v["success_delta"]}

    coverage = _coverage(rows)
    timing = _timing(natural)
    f0_not_worse = f0_a is not None and \
        f0_a["counts"]["candidate_success"] >= f0_a["counts"]["control_success"]
    f0_saving_positive = _saving_positive(f0_a)
    changed_no_matched_loss = bool(
        chg_a is not None and
        chg_a["paired_discordance"]["control_only_success"] == 0)

    gates = {
        "guards_affirmed": all(x["valid"] and x["affirmed"] for x in guards.values()),
        "natural_projects_at_least_6": natural_projects >= 6,
        "family_projects_at_least_6": family_projects >= 6,
        "costs_complete": costs_complete,
        "sample_floors_met": all(x["met"] for x in floors.values()),
        "quality_at_least_primary_control": bool(
            nat_a is not None and
            nat_a["counts"]["candidate_success"] >= nat_a["counts"]["control_success"]),
        "paired_lower_above_minus_0_02": nat_ci is not None and nat_ci[0] > -0.02,
        "no_observed_changed_deterioration": changed_no_matched_loss,
        "family_savings_at_least_20pct": _saving_at_least_20(fam_a),
        "family_savings_ci_excludes_zero": fam_s_ci is not None and fam_s_ci[0] > 0.0,
        "full_population_savings_positive": _saving_positive(nat_a),
        "vs_f0_quality_not_worse": f0_not_worse,
        "vs_f0_savings_positive": f0_saving_positive,
        "f_vs_f0_attribution": f0_not_worse and f0_saving_positive,
        "positive_subtask_coverage_at_least_30pct": coverage["met"],
        "p95_growth_at_most_10pct": timing["met"],
        "no_suspending_incident": not suspended,
        "intervals_available": not intervals_missing}

    return {
        "status": {
            "development_only": True, "measurements_only": True,
            "exploratory": exploratory, "exploratory_reasons": reasons,
            "endpoint_gates_all_met": (not exploratory) and all(gates.values()),
            "permission_granted": False, "activation_authority": False,
            "spending_authority": False},
        "guards": guards,
        "cohorts": cohort_counts,
        "changed_project_count": changed_projects,
        "changed_gate": {"basis": "point_observation",
                         "projects": changed_projects},
        "floors": floors,
        "incidents": {"suspended": suspended, "tickets_with_incident": incident_tickets,
                      "counts": incident_counts},
        "missing_cost_records": {"natural": missing_nat, "synthetic": missing_syn},
        "quality": {
            "assigned_positives_and_real_negatives": _quality(nat_a),
            "family": _quality(fam_a), "changed_natural": _quality(chg_a),
            "changed_by_project": changed_by_project,
            "f_vs_f0": _quality(f0_a),
            "synthetic_negatives_separate": _simple(synthetic)},
        "costs": {
            "family_savings": _saving(fam_a),
            "full_natural_savings": _saving(nat_a),
            "f_vs_f0_attribution": _saving(f0_a)},
        "positive_subtask_coverage_without_inference": coverage,
        "p95_timing": timing,
        "sensitivity": {
            "natural": _sensitivity(nat_a), "family": _sensitivity(fam_a),
            "changed_natural": _sensitivity(chg_a), "f_vs_f0": _sensitivity(f0_a)},
        "endpoint_gates": gates}
