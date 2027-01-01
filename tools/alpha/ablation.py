"""Controlled development trial ablation analysis for Mission Alpha G08.

Pure Python 3.9 standard library. No I/O, network, or external actions.
"""

import math

SCHEMA_RESULT = "alpha.ablation.result.v1"

METRICS = (
    "calls",
    "tokens",
    "cost",
    "wall",
    "cpu",
    "peak_memory",
    "discarded_branches",
    "losing_costs",
)

COMPONENTS = (
    "map",
    "policies",
    "programs",
    "disagreement",
    "selective_invalidation",
    "prediction",
    "optimistic_execution",
    "speculation",
    "evolution",
)

REQUIRED_CONFIGS = (
    ("baseline", "joint") + tuple("loo_" + c for c in COMPONENTS)
)

RUNTIME_MODES = ("warm_interpreter", "native_export")
ORACLE_CONFIG = "oracle"
ORACLE_MODE = "oracle"


def _is_text(value):
    return isinstance(value, str) and len(value) > 0


def _is_number(value):
    return (isinstance(value, int) and not isinstance(value, bool)) or isinstance(
        value, float
    )


def _finite_nonneg(value):
    if not _is_number(value):
        return False
    try:
        number = float(value)
    except (OverflowError, ValueError):
        return False
    return math.isfinite(number) and number >= 0.0


def _json_number(value):
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    return None


def _metric_state(raw):
    if raw is None:
        return ("unknown", None)
    if _finite_nonneg(raw):
        return ("known", raw)
    if isinstance(raw, dict):
        censored = raw.get("censored") is True
        unknown = raw.get("unknown") is True
        if censored and unknown:
            return ("invalid", None)
        if unknown:
            return ("unknown", None)
        if censored:
            lower_bound = raw.get("lower_bound")
            if _finite_nonneg(lower_bound):
                return ("censored", lower_bound)
            return ("invalid", None)
        return ("invalid", None)
    return ("invalid", None)


def _sum_values(values):
    if not values:
        return None
    if all(isinstance(v, int) and not isinstance(v, bool) for v in values):
        return sum(values)
    try:
        total = math.fsum(float(v) for v in values)
    except (OverflowError, ValueError):
        return None
    return _json_number(total)


def _mean_values(values):
    if not values:
        return None
    total = _sum_values(values)
    if total is None:
        return None
    try:
        mean = float(total) / len(values)
    except (OverflowError, ValueError):
        return None
    return _json_number(mean)


def _validate_plan(plan):
    errors = []
    if not isinstance(plan, dict):
        return ["plan must be a mapping"], {}

    if not _is_text(plan.get("plan_id")):
        errors.append("plan_id must be a nonempty string")

    task_digests = {}
    tasks = plan.get("tasks")
    if not isinstance(tasks, list) or not tasks:
        errors.append("tasks must be a nonempty list")
    else:
        for i, task in enumerate(tasks):
            prefix = "tasks[{}]".format(i)
            if not isinstance(task, dict):
                errors.append(prefix + " must be a mapping")
                continue
            task_id = task.get("task_id")
            digest = task.get("initial_input_digest")
            if not _is_text(task_id):
                errors.append(prefix + ".task_id must be a nonempty string")
            if not _is_text(digest):
                errors.append(prefix + ".initial_input_digest must be a nonempty string")
            if _is_text(task_id):
                if task_id in task_digests:
                    errors.append("duplicate task_id: " + task_id)
                elif _is_text(digest):
                    task_digests[task_id] = digest

    configs = plan.get("configurations")
    if not isinstance(configs, list) or any(not isinstance(x, str) for x in configs):
        errors.append("configurations must be a list of strings")
    elif len(configs) != len(REQUIRED_CONFIGS) or set(configs) != set(REQUIRED_CONFIGS):
        errors.append("configurations must equal the required configuration set")

    metrics = plan.get("metrics")
    if not isinstance(metrics, list) or any(not isinstance(x, str) for x in metrics):
        errors.append("metrics must be a list of strings")
    elif len(metrics) != len(METRICS) or set(metrics) != set(METRICS):
        errors.append("metrics must equal the required metric set")

    modes = plan.get("runtime_modes")
    if not isinstance(modes, list) or any(not isinstance(x, str) for x in modes):
        errors.append("runtime_modes must be a list of strings")
    elif len(modes) != len(RUNTIME_MODES) or set(modes) != set(RUNTIME_MODES):
        errors.append("runtime_modes must equal the required runtime mode set")

    if plan.get("selection_and_checks_included") is not True:
        errors.append("selection_and_checks_included must be true")

    return errors, task_digests


def _index_observations(observations, task_digests):
    errors = []
    index = {}
    invalid_keys = set()

    if not isinstance(observations, list):
        return ["observations must be a list"], index, invalid_keys

    id_counts = {}
    for obs in observations:
        if not isinstance(obs, dict):
            continue
        observation_id = obs.get("observation_id")
        if _is_text(observation_id):
            id_counts[observation_id] = id_counts.get(observation_id, 0) + 1
    duplicate_ids = {oid for oid, count in id_counts.items() if count > 1}

    for i, obs in enumerate(observations):
        prefix = "observations[{}]".format(i)
        if not isinstance(obs, dict):
            errors.append(prefix + " must be a mapping")
            continue

        local_errors = []

        observation_id = obs.get("observation_id")
        if not _is_text(observation_id):
            local_errors.append(prefix + ".observation_id must be a nonempty string")
        elif observation_id in duplicate_ids:
            local_errors.append(prefix + ": duplicate observation_id " + observation_id)

        task_id = obs.get("task_id")
        task_key = task_id if _is_text(task_id) else None
        if task_key is None or task_key not in task_digests:
            local_errors.append(prefix + ".task_id must match a plan task")
        else:
            digest = obs.get("initial_input_digest")
            if not _is_text(digest) or digest != task_digests[task_key]:
                local_errors.append(
                    prefix + ".initial_input_digest must match plan task digest"
                )

        config = obs.get("config")
        mode = obs.get("mode")
        if config == ORACLE_CONFIG:
            if mode != ORACLE_MODE:
                local_errors.append(prefix + ".oracle observation must use mode oracle")
        elif config in REQUIRED_CONFIGS:
            if mode not in RUNTIME_MODES:
                local_errors.append(
                    prefix + ".mode must be warm_interpreter or native_export"
                )
            if obs.get("selection_and_checks_included") is not True:
                local_errors.append(
                    prefix + ".selection_and_checks_included must be true"
                )
        else:
            local_errors.append(prefix + ".config is not declared")

        if obs.get("status") not in ("ok", "failed"):
            local_errors.append(prefix + ".status must be ok or failed")

        metrics = obs.get("metrics", {})
        if not isinstance(metrics, dict):
            local_errors.append(prefix + ".metrics must be a mapping when present")
        else:
            for name in metrics:
                if name not in METRICS:
                    local_errors.append(
                        prefix + ".metrics has undeclared metric " + repr(name)
                    )

        if isinstance(metrics, dict) and obs.get("status") == "ok":
            cost_kind, cost_value = _metric_state(metrics.get("cost"))
            losing_kind, losing_value = _metric_state(metrics.get("losing_costs"))
            if cost_kind == "known" and losing_kind in ("known", "censored"):
                if losing_value > cost_value:
                    local_errors.append(
                        prefix + ".losing_costs exceeds known cost"
                    )

        key = None
        if _is_text(task_key) and _is_text(mode) and _is_text(config):
            key = (task_key, mode, config)

        if local_errors:
            errors.extend(local_errors)
            if key is not None:
                invalid_keys.add(key)
                index.pop(key, None)
            continue

        if key in index or key in invalid_keys:
            errors.append(prefix + ": duplicate observation for key " + repr(key))
            invalid_keys.add(key)
            index.pop(key, None)
        else:
            index[key] = obs

    return errors, index, invalid_keys


def _aggregate_single(task_ids, index, invalid_keys, mode, config):
    failed_task_ids = []
    values = {metric: [] for metric in METRICS}
    counts = {
        metric: {"known": 0, "censored": 0, "unknown": 0, "invalid": 0}
        for metric in METRICS
    }

    rows = 0
    ok_rows = 0
    failed_rows = 0
    missing_rows = 0
    invalid_rows = 0

    for task_id in task_ids:
        key = (task_id, mode, config)
        if key in invalid_keys:
            invalid_rows += 1
            continue
        obs = index.get(key)
        if obs is None:
            missing_rows += 1
            continue

        rows += 1
        if obs.get("status") == "failed":
            failed_rows += 1
            failed_task_ids.append(task_id)
            continue

        ok_rows += 1
        metrics = obs.get("metrics", {})
        for metric in METRICS:
            kind, value = _metric_state(metrics.get(metric))
            counts[metric][kind] += 1
            if kind == "known":
                values[metric].append(value)

    metric_out = {}
    for metric in METRICS:
        metric_values = values[metric]
        metric_out[metric] = {
            "known_count": len(metric_values),
            "known_sum": _sum_values(metric_values),
            "known_mean": _mean_values(metric_values),
            "censored_count": counts[metric]["censored"],
            "unknown_count": counts[metric]["unknown"],
            "invalid_count": counts[metric]["invalid"],
        }

    return {
        "rows": rows,
        "ok_rows": ok_rows,
        "failed_rows": failed_rows,
        "missing_rows": missing_rows,
        "invalid_rows": invalid_rows,
        "failed_task_ids": sorted(failed_task_ids),
        "metrics": metric_out,
    }


def _compare_config(task_ids, index, invalid_keys, config, reference="baseline"):
    result = {}

    for mode in RUNTIME_MODES:
        metric_out = {}
        for metric in METRICS:
            metric_out[metric] = {
                "delta_count": 0,
                "delta_sum": None,
                "delta_mean": None,
                "negative_count": 0,
                "zero_count": 0,
                "positive_count": 0,
                "negative_task_ids": [],
                "zero_task_ids": [],
                "positive_task_ids": [],
                "missing_task_ids": [],
                "failed_task_ids": [],
                "censored_task_ids": [],
                "unknown_task_ids": [],
                "invalid_task_ids": [],
            }

        deltas = {metric: [] for metric in METRICS}

        for task_id in task_ids:
            baseline_key = (task_id, mode, reference)
            config_key = (task_id, mode, config)

            if baseline_key in invalid_keys or config_key in invalid_keys:
                for metric in METRICS:
                    metric_out[metric]["invalid_task_ids"].append(task_id)
                continue

            baseline = index.get(baseline_key)
            candidate = index.get(config_key)

            if baseline is None or candidate is None:
                for metric in METRICS:
                    metric_out[metric]["missing_task_ids"].append(task_id)
                continue

            if baseline.get("status") == "failed" or candidate.get("status") == "failed":
                for metric in METRICS:
                    metric_out[metric]["failed_task_ids"].append(task_id)
                continue

            baseline_metrics = baseline.get("metrics", {})
            candidate_metrics = candidate.get("metrics", {})

            for metric in METRICS:
                b_kind, b_value = _metric_state(baseline_metrics.get(metric))
                c_kind, c_value = _metric_state(candidate_metrics.get(metric))

                if b_kind == "known" and c_kind == "known":
                    try:
                        delta = _json_number(c_value - b_value)
                    except (OverflowError, TypeError, ValueError):
                        delta = None
                    if delta is None:
                        metric_out[metric]["invalid_task_ids"].append(task_id)
                        continue
                    deltas[metric].append(delta)
                    if delta < 0:
                        metric_out[metric]["negative_count"] += 1
                        metric_out[metric]["negative_task_ids"].append(task_id)
                    elif delta > 0:
                        metric_out[metric]["positive_count"] += 1
                        metric_out[metric]["positive_task_ids"].append(task_id)
                    else:
                        metric_out[metric]["zero_count"] += 1
                        metric_out[metric]["zero_task_ids"].append(task_id)
                elif b_kind == "invalid" or c_kind == "invalid":
                    metric_out[metric]["invalid_task_ids"].append(task_id)
                elif b_kind == "censored" or c_kind == "censored":
                    metric_out[metric]["censored_task_ids"].append(task_id)
                else:
                    metric_out[metric]["unknown_task_ids"].append(task_id)

        for metric in METRICS:
            values = deltas[metric]
            metric_out[metric]["delta_count"] = len(values)
            metric_out[metric]["delta_sum"] = _sum_values(values)
            metric_out[metric]["delta_mean"] = _mean_values(values)
            for field in (
                "negative_task_ids",
                "zero_task_ids",
                "positive_task_ids",
                "missing_task_ids",
                "failed_task_ids",
                "censored_task_ids",
                "unknown_task_ids",
                "invalid_task_ids",
            ):
                metric_out[metric][field] = sorted(metric_out[metric][field])

        result[mode] = metric_out

    return result


def analyze(plan, observations):
    """Return a JSON-safe aggregate for a frozen plan and trial observations.

    Units: cost and losing_costs in USD micro, cpu and wall in ns, peak_memory
    in bytes; calls, tokens and discarded_branches are counts. Deltas are
    candidate minus reference, so negative means less use. Losing branch costs
    are already included in cost and losing_costs.
    """
    plan_errors, task_digests = _validate_plan(plan)
    if plan_errors:
        plan_id = None
        if isinstance(plan, dict) and _is_text(plan.get("plan_id")):
            plan_id = plan.get("plan_id")
        return {
            "schema": SCHEMA_RESULT,
            "ok": False,
            "plan_id": plan_id,
            "errors": plan_errors,
            "benefit_inferred": False,
        }

    task_ids = sorted(task_digests.keys())
    observation_errors, index, invalid_keys = _index_observations(
        observations, task_digests
    )

    configurations = {}
    for config in REQUIRED_CONFIGS:
        configurations[config] = {
            mode: _aggregate_single(task_ids, index, invalid_keys, mode, config)
            for mode in RUNTIME_MODES
        }

    oracle = _aggregate_single(
        task_ids, index, invalid_keys, ORACLE_MODE, ORACLE_CONFIG
    )

    comparisons = {}
    for config in REQUIRED_CONFIGS:
        if config == "baseline":
            continue
        comparisons[config] = _compare_config(task_ids, index, invalid_keys, config)

    ablations = {}
    for component in COMPONENTS:
        config = "loo_" + component
        ablations[config] = _compare_config(
            task_ids, index, invalid_keys, config, "joint"
        )

    return {
        "schema": SCHEMA_RESULT,
        "ok": len(observation_errors) == 0,
        "plan_id": plan.get("plan_id"),
        "selection_and_checks_included": plan.get("selection_and_checks_included") is True,
        "runtime_modes": list(RUNTIME_MODES),
        "task_ids": task_ids,
        "configurations": configurations,
        "comparisons": comparisons,
        "ablations": ablations,
        "oracle": oracle,
        "benefit_inferred": False,
        "errors": observation_errors,
    }
