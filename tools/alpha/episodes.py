"""Analyze preassigned integration episodes."""
from . import comparisons

ARMS = comparisons.INTEGRATION_ARMS
CONTINUATIONS = comparisons.CONTINUATIONS
STATUSES = ("completed", "failed", "censored")
FIELDS = frozenset((
    "episode", "checkpoint", "continuation", "arm", "authority",
    "status", "cost_nanodollars", "prior_cost_nanodollars",
))


def _value(observation, name):
    if name not in observation:
        return None
    value = observation[name]
    if value is not None and (type(value) is not int or value < 0):
        raise ValueError(name + " must be a non-negative integer")
    return value


def _known_cost(observation):
    direct = _value(observation, "cost_nanodollars")
    prior = _value(observation, "prior_cost_nanodollars")
    known = (0 if direct is None else direct) + (0 if prior is None else prior)
    complete = direct is not None and prior is not None
    return known, complete


def _binding(observation):
    if not isinstance(observation, dict) or set(observation) - FIELDS:
        raise ValueError("invalid observation fields")
    for field in ("episode", "checkpoint", "continuation", "arm", "authority"):
        value = observation.get(field)
        if not isinstance(value, str) or not value:
            raise ValueError("observation binding incomplete")
    return (
        observation["checkpoint"],
        observation["continuation"],
        observation["arm"],
    )


def _withheld_summary():
    return {
        "status": "withheld",
        "assigned_episodes": 0,
        "by_arm_continuation": {},
        "joint_all_three_successes": {a: 0 for a in ARMS},
        "cash_nanodollars": {a: None for a in ARMS},
        "known_cash_nanodollars": {a: 0 for a in ARMS},
        "total_cash_nanodollars": None,
        "known_total_cash_nanodollars": 0,
    }


def _new_cell():
    return {
        "assigned": 0,
        "completed": 0,
        "failed": 0,
        "censored": 0,
        "verified_successes": 0,
        "_known": 0,
        "_unknown": False,
    }


def analyze(inputs, observations, verify_inputs, verify_outcome):
    if not callable(verify_inputs):
        raise ValueError("input verifier required")
    if observations is None:
        items = []
    elif not isinstance(observations, (list, tuple)):
        raise ValueError("observations must be a list")
    else:
        items = list(observations)

    if verify_inputs(inputs) is not True:
        if items:
            raise ValueError("observations are not permitted when inputs are withheld")
        return _withheld_summary()

    if inputs is None or comparisons._integration_map(inputs) is None:
        raise ValueError("verified integration inputs required")

    episodes = comparisons.materialize_integration_episodes(inputs)
    if len(episodes) != 90 or any(
        episode.get("parity") == "withheld" for episode in episodes
    ):
        raise ValueError("verified integration assignment required")
    if any(episode.get("authority") == "withheld" for episode in episodes):
        if items:
            raise ValueError("observations are not permitted when inputs are withheld")
        return _withheld_summary()

    if items and not callable(verify_outcome):
        raise ValueError("outcome verifier required")

    by_binding = {}
    identities = set()
    for episode in episodes:
        key = (episode["checkpoint"], episode["continuation"], episode["arm"])
        identity = episode["episode"]
        if (
            key in by_binding
            or identity in identities
            or episode["arm"] not in ARMS
            or episode["continuation"] not in CONTINUATIONS
        ):
            raise ValueError("invalid assigned episode")
        by_binding[key] = episode
        identities.add(identity)

    observed = {}
    for observation in items:
        key = _binding(observation)
        episode = by_binding.get(key)
        if episode is None:
            raise ValueError("unassigned observation")
        if observation["episode"] != episode["episode"]:
            raise ValueError("episode mismatch")
        if observation["authority"] != episode["authority"]:
            raise ValueError("authority mismatch")
        if key in observed:
            raise ValueError("duplicate result")
        observed[key] = observation

    cells = {
        arm: {continuation: _new_cell() for continuation in CONTINUATIONS}
        for arm in ARMS
    }
    successes = {}

    for episode in episodes:
        key = (episode["checkpoint"], episode["continuation"], episode["arm"])
        cell = cells[episode["arm"]][episode["continuation"]]
        cell["assigned"] += 1
        observation = observed.get(key)
        if observation is None:
            cell["censored"] += 1
            cell["_unknown"] = True
            continue
        status = observation.get("status")
        if not isinstance(status, str) or status not in STATUSES:
            raise ValueError("invalid status")
        known_cost, complete = _known_cost(observation)
        cell["_known"] += known_cost
        if not complete:
            cell["_unknown"] = True
        if status == "censored":
            cell["censored"] += 1
            cell["_unknown"] = True
        elif status == "failed":
            cell["failed"] += 1
        else:
            try:
                verified = verify_outcome(dict(episode), dict(observation)) is True
            except Exception:
                verified = False
            if verified:
                cell["completed"] += 1
                cell["verified_successes"] += 1
                tag = (episode["checkpoint"], episode["arm"])
                successes.setdefault(tag, set()).add(episode["continuation"])
            else:
                cell["failed"] += 1

    joint = {a: 0 for a in ARMS}
    for (_checkpoint, arm), found in successes.items():
        if len(found) == len(CONTINUATIONS):
            joint[arm] += 1

    by_arm_continuation = {}
    arm_cash = {}
    arm_known = {}
    for arm in ARMS:
        by_arm_continuation[arm] = {}
        known_total = 0
        unknown = False
        for continuation in CONTINUATIONS:
            cell = cells[arm][continuation]
            cash = None if cell["_unknown"] else cell["_known"]
            known_total += cell["_known"]
            unknown = unknown or cell["_unknown"]
            by_arm_continuation[arm][continuation] = {
                "assigned": cell["assigned"],
                "completed": cell["completed"],
                "failed": cell["failed"],
                "censored": cell["censored"],
                "verified_successes": cell["verified_successes"],
                "cash_nanodollars": cash,
                "known_cash_nanodollars": cell["_known"],
            }
        arm_known[arm] = known_total
        arm_cash[arm] = None if unknown else known_total

    total_known = sum(arm_known.values())
    total_cash = (
        None if any(v is None for v in arm_cash.values()) else total_known
    )

    return {
        "status": "analyzed",
        "assigned_episodes": len(episodes),
        "by_arm_continuation": by_arm_continuation,
        "joint_all_three_successes": joint,
        "cash_nanodollars": arm_cash,
        "known_cash_nanodollars": arm_known,
        "total_cash_nanodollars": total_cash,
        "known_total_cash_nanodollars": total_known,
    }
