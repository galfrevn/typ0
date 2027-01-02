import math
import random

_KEYS = ("project", "ticket", "control_success", "candidate_success",
         "control_nanousd", "candidate_nanousd")
_KSET = frozenset(_KEYS)
_DRAWS = 10000
_SEED = 1245
_Z = 1.959963984540054
_HALF_WIDTH = 0.02
_EPISODES_7200 = 7200
_DEFFS = (1.0, 1.5, 2.0, 3.0)
_AGG_KEYS = ("n", "cs", "as", "cc_known", "ac_known", "cc_missing", "ac_missing",
              "both", "both_fail", "control_only", "candidate_only")
_MAX_NS = (1 << 63) - 1


def _new_agg():
    return {k: 0 for k in _AGG_KEYS}


def _add_into(dst, src):
    for k in _AGG_KEYS:
        dst[k] += src[k]


def _sub(total, part):
    return {k: total[k] - part[k] for k in _AGG_KEYS}


def _agg_cost(a, known, missing):
    if a[missing] > 0:
        return None
    return a[known]


def _delta(a):
    return None if a["n"] == 0 else (a["as"] - a["cs"]) / a["n"]


def _savings(cc, ac, cs, as_):
    if cc is None or ac is None or cs == 0 or as_ == 0 or cc == 0:
        return None
    den = cc * as_
    num = den - ac * cs
    return num / den


def _q_sorted(xs, p):
    k = (len(xs) - 1) * p
    lo, hi = int(math.floor(k)), int(math.ceil(k))
    if lo == hi:
        return xs[lo]
    return xs[lo] + (xs[hi] - xs[lo]) * (k - lo)


def _ci(xs):
    if not xs:
        return None
    s = sorted(xs)
    return [_q_sorted(s, 0.025), _q_sorted(s, 0.975)]


def _wilson_upper(k, n, z=_Z):
    p = k / n
    den = 1.0 + z * z / n
    center = (p + z * z / (2.0 * n)) / den
    rad = z * math.sqrt((p * (1.0 - p) + z * z / (4.0 * n)) / n) / den
    return min(1.0, center + rad)


def _p95(values):
    if not values:
        return None
    s = sorted(values)
    return s[max(1, int(math.ceil(0.95 * len(s)))) - 1]


def _mul(x, y, label):
    if y is None:
        return None
    return x * y


def _collect(rows):
    if type(rows) not in (list, tuple) or not rows:
        raise ValueError("rows must be a nonempty list or tuple")
    seen = set()
    order = []
    project_aggs = {}
    total = _new_agg()
    out = []
    for i, r in enumerate(rows):
        if type(r) is not dict or frozenset(r.keys()) != _KSET:
            raise ValueError("row %d must have exactly the required keys" % i)
        p, t = r["project"], r["ticket"]
        if type(p) is not str or type(t) is not str or not p or not t or p != p.strip() or t != t.strip():
            raise ValueError("project and ticket must be nonempty strings without surrounding whitespace")
        cs, as_ = r["control_success"], r["candidate_success"]
        if type(cs) is not bool or type(as_) is not bool:
            raise ValueError("success values must be booleans")
        cc = r["control_nanousd"]
        ac = r["candidate_nanousd"]
        for v in (cc, ac):
            if v is not None and (type(v) is not int or v < 0 or v > _MAX_NS):
                raise ValueError("cost must be an integer nanodollar amount in 0..2**63-1 or None")
        if (p, t) in seen:
            raise ValueError("duplicate project and ticket")
        seen.add((p, t))
        cs_i, as_i = int(cs), int(as_)
        if p not in project_aggs:
            order.append(p)
            project_aggs[p] = _new_agg()
        a = project_aggs[p]
        a["n"] += 1
        a["cs"] += cs_i
        a["as"] += as_i
        a["cc_known"] += 0 if cc is None else cc
        a["ac_known"] += 0 if ac is None else ac
        a["cc_missing"] += int(cc is None)
        a["ac_missing"] += int(ac is None)
        a["both"] += int(cs_i and as_i)
        a["both_fail"] += int(not cs_i and not as_i)
        a["control_only"] += int(cs_i and not as_i)
        a["candidate_only"] += int(not cs_i and as_i)
        out.append((cs_i, as_i, cc, ac))
    for p in order:
        _add_into(total, project_aggs[p])
    return order, project_aggs, total, out


def analyze(rows):
    order, project_aggs, total, rows = _collect(rows)

    per_project = {}
    for p in order:
        a = project_aggs[p]
        cc = _agg_cost(a, "cc_known", "cc_missing")
        ac = _agg_cost(a, "ac_known", "ac_missing")
        per_project[p] = {
            "tickets": a["n"], "control_success": a["cs"],
            "candidate_success": a["as"],
            "control_rate": a["cs"] / a["n"],
            "candidate_rate": a["as"] / a["n"],
            "success_delta": _delta(a),
            "control_nanousd": cc, "candidate_nanousd": ac,
            "relative_savings_per_success": _savings(cc, ac, a["cs"], a["as"]),
            "control_only": a["control_only"],
            "candidate_only": a["candidate_only"],
            "missing_cost_records": a["cc_missing"] + a["ac_missing"]
        }

    lopo = {}
    for p in order:
        a = _sub(total, project_aggs[p])
        cc = _agg_cost(a, "cc_known", "cc_missing")
        ac = _agg_cost(a, "ac_known", "ac_missing")
        lopo[p] = {"tickets": a["n"], "success_delta": _delta(a),
                   "relative_savings_per_success": _savings(cc, ac, a["cs"], a["as"])}

    full_delta = _delta(total)
    lo = hi = s_lo = s_hi = None
    count = 0
    n = total["n"] - 1
    for cs_r, as_r, cc, ac in rows:
        cs = total["cs"] - cs_r
        as_ = total["as"] - as_r
        if n != 0:
            d = (as_ - cs) / n
            lo = d if lo is None or d < lo else lo
            hi = d if hi is None or d > hi else hi
        if total["cc_missing"] > int(cc is None) or total["ac_missing"] > int(ac is None):
            continue
        s = _savings(total["cc_known"] - (cc or 0), total["ac_known"] - (ac or 0), cs, as_)
        if s is not None:
            s_lo = s if s_lo is None or s < s_lo else s_lo
            s_hi = s if s_hi is None or s > s_hi else s_hi
            count += 1
    any_missing = total["cc_missing"] > 0 or total["ac_missing"] > 0
    clusters = [project_aggs[p] for p in order]
    np = len(clusters)
    rng = random.Random(_SEED)
    ddraws, sdraws = [], []
    undefined_savings = missing_cost_draws = zero_control_cost_draws = 0
    zero_c = zero_a = both_zero = any_zero = 0
    if np == 1:
        a = clusters[0]
        dc, da, dt = a["cs"], a["as"], a["n"]
        cck, ack = a["cc_known"], a["ac_known"]
        missing = bool(a["cc_missing"] or a["ac_missing"])
        value = (da - dc) / dt
        if not math.isfinite(value):
            raise ValueError("nonfinite bootstrap delta")
        if dc == 0:
            zero_c = _DRAWS
        if da == 0:
            zero_a = _DRAWS
        if dc == 0 and da == 0:
            both_zero = _DRAWS
        if dc == 0 or da == 0:
            any_zero = _DRAWS
        if missing:
            missing_cost_draws = _DRAWS
        elif cck == 0:
            zero_control_cost_draws = _DRAWS
        s = None if missing else _savings(cck, ack, dc, da)
        if s is None:
            undefined_savings = _DRAWS
    else:
        for _ in range(_DRAWS):
            dc = da = dt = 0
            cck = ack = 0
            missing = False
            for __ in range(np):
                a = clusters[rng.randrange(np)]
                dc += a["cs"]
                da += a["as"]
                dt += a["n"]
                cck += a["cc_known"]
                ack += a["ac_known"]
                if a["cc_missing"] or a["ac_missing"]:
                    missing = True
            value = (da - dc) / dt
            if not math.isfinite(value):
                raise ValueError("nonfinite bootstrap delta")
            ddraws.append(value)
            if dc == 0:
                zero_c += 1
            if da == 0:
                zero_a += 1
            if dc == 0 and da == 0:
                both_zero += 1
            if dc == 0 or da == 0:
                any_zero += 1
            if missing:
                missing_cost_draws += 1
            elif cck == 0:
                zero_control_cost_draws += 1
            s = None if missing else _savings(cck, ack, dc, da)
            if s is None:
                undefined_savings += 1
            else:
                sdraws.append(s)

    cc_total = _agg_cost(total, "cc_known", "cc_missing")
    ac_total = _agg_cost(total, "ac_known", "ac_missing")
    discord = total["control_only"] + total["candidate_only"]
    q_upper = _wilson_upper(discord, total["n"])
    n_iid = max(1, int(math.ceil(_Z * _Z * q_upper / (_HALF_WIDTH * _HALF_WIDTH))))
    by_deff = {str(d): int(math.ceil(n_iid * d)) for d in _DEFFS}

    complete = not any_missing
    ctrl_p95 = cand_p95 = episode_allow = episode_total = None
    if complete:
        ctrl_p95 = _p95([r[2] for r in rows])
        cand_p95 = _p95([r[3] for r in rows])
        episode_allow = max(ctrl_p95, cand_p95)
        episode_total = _mul(_EPISODES_7200, episode_allow, "illustrative total")

    return {
        "status": {"scope": "development_only", "exploratory": True,
                   "fewer_than_six_projects": np < 6, "public_claim": False,
                   "authorization_implied": False, "spending_implied": False,
                   "reporting_only": True},
        "project_order": order,
        "counts": {
            "records": total["n"], "projects": np,
            "control_success": total["cs"], "candidate_success": total["as"],
            "control_rate": total["cs"] / total["n"],
            "candidate_rate": total["as"] / total["n"],
            "success_delta_candidate_minus_control": full_delta,
            "control_total_nanousd": cc_total,
            "candidate_total_nanousd": ac_total,
            "control_cost_per_success_nanousd": None if cc_total is None or total["cs"] == 0 else cc_total / total["cs"],
            "candidate_cost_per_success_nanousd": None if ac_total is None or total["as"] == 0 else ac_total / total["as"],
            "relative_savings_per_success": _savings(cc_total, ac_total, total["cs"], total["as"]),
            "missing_control_cost_records": total["cc_missing"],
            "missing_candidate_cost_records": total["ac_missing"]
        },
        "paired_discordance": {
            "both_success": total["both"], "both_failure": total["both_fail"],
            "control_only_success": total["control_only"],
            "candidate_only_success": total["candidate_only"],
            "discordant_total": discord
        },
        "per_project": per_project,
        "leave_one_project_out": lopo,
        "leave_one_ticket_out": {
            "success_delta_min": lo,
            "success_delta_max": hi,
            "max_abs_delta_shift": max(abs(lo - full_delta), abs(hi - full_delta)) if lo is not None and full_delta is not None else None,
            "relative_savings_defined_cases": count,
            "relative_savings_min": s_lo,
            "relative_savings_max": s_hi
        },
        "bootstrap": {
            "draws": _DRAWS, "seed": _SEED, "cluster_unit": "project",
            "cluster_count": np, "order_preserved": True,
            "success_delta_ci95": None if np < 2 else _ci(ddraws),
            "relative_savings_ci95": None if any_missing or np < 2 else _ci(sdraws),
            "interval_note": "percentile intervals suppressed when fewer than two project clusters",
            "defined_savings_draws": _DRAWS - undefined_savings,
            "undefined_savings_draws": undefined_savings,
            "missing_cost_draws": missing_cost_draws,
            "zero_control_success_draws": zero_c,
            "zero_candidate_success_draws": zero_a,
            "both_arm_no_success_draws": both_zero,
            "any_arm_no_success_draws": any_zero,
            "zero_control_cost_draws": zero_control_cost_draws
        },
        "planning": {
            "discordance_rate": discord / total["n"],
            "discordance_wilson_upper95": q_upper,
            "target_half_width": _HALF_WIDTH, "confidence_z": _Z,
            "iid_formula": "ceil(z^2 * discordance_wilson_upper95 / target_half_width^2)",
            "required_tickets_iid": n_iid,
            "required_tickets_by_design_effect": by_deff,
            "design_effect_basis": "transparent sensitivity scenarios, not estimated from bootstrap"
        },
        "plan_cost": {
            "basis": "illustrative max of the two observed route p95 values per single episode times 7200 episodes, observed p95 is not an upper bound and this is not a guaranteed cap",
            "cost_complete": complete,
            "observed_route_p95_nanousd": {"control": ctrl_p95, "candidate": cand_p95},
            "illustrative_episode_allowance_nanousd": episode_allow,
            "extrapolation_7200_episodes": {
                "episodes": _EPISODES_7200,
                "illustrative_total_nanousd": episode_total,
                "illustrative_total_usd": None if episode_total is None else episode_total / 1e9,
                "guaranteed_cap": False
            },
            "authorization_implied": False,
            "spending_implied": False
        }
    }
