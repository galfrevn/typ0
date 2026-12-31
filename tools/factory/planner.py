from . import protocol
from .resources import Resources


_FIELDS = (
    "cost_microusd", "cpu_ms", "wall_ms", "memory_bytes",
    "disk_bytes", "processes", "workers",
)


def _require(condition, code):
    if not condition:
        raise ValueError(code)


def _vec(resources):
    return tuple(getattr(resources, name) for name in _FIELDS)


def _path_parts(path):
    base = path[:-1] if path.endswith("/") else path
    return tuple(base.split("/"))


def _path_parts_fold(path):
    return tuple(part.casefold() for part in _path_parts(path))


def _parse_paths(value):
    if type(value) is tuple:
        value = list(value)
    _require(type(value) is list and protocol._paths(value), "invalid_paths")
    return tuple(_path_parts(path) for path in value)


def _covered(parts, roots):
    for root in roots:
        if len(parts) >= len(root) and parts[:len(root)] == root:
            return True
    return False


def _overlap(left, right):
    shorter = min(len(left), len(right))
    return left[:shorter] == right[:shorter]


def _conflicts(left_scope, right_scope):
    left_read, left_write = left_scope
    right_read, right_write = right_scope
    for write in left_write:
        for other in right_read + right_write:
            if _overlap(write, other):
                return True
    for write in right_write:
        for read in left_read:
            if _overlap(write, read):
                return True
    return False


def _valid_base(base):
    return (
        type(base) is dict
        and set(base) == {"revision", "tree", "selection", "snapshot"}
        and all(protocol._id(base[key]) for key in base)
    )


def _scenario_refs(scenarios):
    if type(scenarios) is dict:
        values = tuple(scenarios.keys())
    elif type(scenarios) in (tuple, list):
        values = tuple(scenarios)
    else:
        raise ValueError("invalid_scenarios")
    _require(len(values) <= 4096, "invalid_scenarios")
    _require(all(protocol._id(value) for value in values), "invalid_scenarios")
    _require(len(set(values)) == len(values), "duplicate_scenario")
    return frozenset(values)


class FactoryPlanner:
    def __init__(
        self,
        project,
        pinned_base,
        scenarios,
        allowed_read,
        allowed_write,
        wave_cap,
        total_workers,
        cost_ceiling_microusd,
        attempt_ceiling,
        second_ceiling,
    ):
        protocol.validate(project, "project")
        _require(_valid_base(pinned_base), "invalid_pinned_base")
        _require(type(wave_cap) is Resources, "invalid_wave_cap")
        _require(protocol._uint(total_workers), "invalid_total_workers")
        _require(protocol._uint(cost_ceiling_microusd), "invalid_cost_ceiling")
        _require(protocol._uint(attempt_ceiling), "invalid_attempt_ceiling")
        _require(protocol._uint(second_ceiling), "invalid_second_ceiling")
        _require(
            cost_ceiling_microusd <= project["budget_microusd"],
            "cost_exceeds_project_budget",
        )
        self.project = project
        self.pinned_base = dict(pinned_base)
        self.scenarios = _scenario_refs(scenarios)
        self.allowed_read = _parse_paths(allowed_read)
        self.allowed_write = _parse_paths(allowed_write)
        self.wave_cap = wave_cap
        self.total_workers = total_workers
        self.cost_ceiling = cost_ceiling_microusd
        self.attempt_ceiling = attempt_ceiling
        self.second_ceiling = second_ceiling

    def _scope_allowed(self, scope, read_roots, write_roots):
        reads = tuple(_path_parts(path) for path in scope["read"])
        writes = tuple(_path_parts(path) for path in scope["write"])
        return (
            all(_covered(path, read_roots) for path in reads)
            and all(_covered(path, write_roots) for path in writes)
        )

    def _check_job_admissible(self, job, estimate):
        _require(job["project_id"] == self.project["project_id"], "project_mismatch")
        _require(job["base"] == self.pinned_base, "base_mismatch")
        _require(
            job["policy_ref"] == self.project["policy_ref"],
            "policy_mismatch",
        )
        _require(job["acceptance_ref"] in self.scenarios, "unknown_scenario")
        reads = tuple(_path_parts(path) for path in job["scope"]["read"])
        writes = tuple(_path_parts(path) for path in job["scope"]["write"])
        _require(
            all(_covered(path, self.allowed_read) for path in reads)
            and all(_covered(path, self.allowed_write) for path in writes),
            "scope_denied",
        )
        _require(type(estimate) is Resources, "invalid_estimate")

        limits = job["limits"]
        _require(
            estimate.cost_microusd <= limits["cost_microusd"],
            "cost_limit",
        )
        _require(estimate.workers <= limits["workers"], "worker_limit")
        _require(
            estimate.wall_ms <= limits["seconds"] * 1000,
            "seconds_limit",
        )

        estimate_vec = _vec(estimate)
        cap_vec = _vec(self.wave_cap)
        _require(
            all(used <= cap for used, cap in zip(estimate_vec, cap_vec)),
            "wave_cap",
        )

    def _prepare(self, jobs, estimates):
        _require(type(jobs) is tuple and len(jobs) <= 256, "invalid_jobs")
        _require(type(estimates) is dict, "invalid_estimates")

        job_map = {}
        for raw in jobs:
            _require(type(raw) is dict, "invalid_job")
            validated = protocol.validate(raw, "job")
            job_id = validated["job_id"]
            _require(job_id not in job_map, "duplicate_job")
            estimate = estimates.get(job_id)
            self._check_job_admissible(validated, estimate)
            job_map[job_id] = (validated, estimate)

        _require(set(estimates) == set(job_map), "estimate_set_mismatch")

        dependencies = {}
        scopes = {}
        total_workers = 0
        total_cost = 0
        total_attempts = 0
        total_wall_ms = 0

        for job_id, (job, estimate) in job_map.items():
            dependencies[job_id] = frozenset(job["depends_on"])
            reads = tuple(_path_parts_fold(p) for p in job["scope"]["read"])
            writes = tuple(_path_parts_fold(p) for p in job["scope"]["write"])
            scopes[job_id] = (reads, writes)
            total_workers += estimate.workers
            total_cost += estimate.cost_microusd
            total_attempts += job["limits"]["attempts"]
            total_wall_ms += estimate.wall_ms

        for job_id, deps in dependencies.items():
            _require(all(dep in job_map for dep in deps), "unknown_dependency")

        _require(total_workers <= self.total_workers, "total_worker_cap")
        _require(total_cost <= self.cost_ceiling, "total_cost_cap")
        _require(total_attempts <= self.attempt_ceiling, "attempt_cap")
        _require(
            total_wall_ms <= self.second_ceiling * 1000,
            "total_seconds_cap",
        )

        remaining = set(job_map)
        scheduled = set()
        waves = []
        order = []
        cap_vec = _vec(self.wave_cap)

        while remaining:
            ready = sorted(
                job_id for job_id in remaining
                if dependencies[job_id] <= scheduled
            )
            _require(ready, "dependency_cycle")

            chosen = []
            aggregate = [0] * len(_FIELDS)

            for job_id in ready:
                if any(_conflicts(scopes[job_id], scopes[other])
                       for other in chosen):
                    continue
                estimate_vec = _vec(job_map[job_id][1])
                prospective = tuple(
                    used + add for used, add in zip(aggregate, estimate_vec)
                )
                if any(value > cap for value, cap in zip(prospective, cap_vec)):
                    continue
                chosen.append(job_id)
                aggregate = list(prospective)

            _require(chosen, "wave_cap")
            chosen_tuple = tuple(chosen)
            waves.append({
                "index": len(waves) + 1,
                "jobs": chosen_tuple,
                "resources": Resources(*aggregate),
            })
            order.extend(chosen_tuple)
            scheduled.update(chosen_tuple)
            remaining.difference_update(chosen_tuple)

        plan = {
            "waves": tuple(waves),
            "order": tuple(order),
            "totals": {
                "cost_microusd": total_cost,
                "workers": total_workers,
                "attempts": total_attempts,
                "wall_ms": total_wall_ms,
            },
        }
        return plan, {key: value[0] for key, value in job_map.items()}

    def plan(self, jobs, estimates):
        plan, _ = self._prepare(jobs, estimates)
        return plan

    def _live_allowed(self, live):
        if (
            type(live) is not dict
            or set(live) != {"base", "policy_ref", "read", "write"}
            or live["base"] != self.pinned_base
            or live["policy_ref"] != self.project["policy_ref"]
        ):
            return False
        try:
            read_roots = _parse_paths(live["read"])
            write_roots = _parse_paths(live["write"])
        except (TypeError, ValueError):
            return False
        return read_roots, write_roots

    def _check_event(self, event, job):
        try:
            event = protocol.validate(event)
        except protocol.ProtocolError:
            return "invalid_event"
        checks = (
            (event["stream_kind"] == "job", "event_stream"),
            (event["type"] == "job.accepted", "event_type"),
            (event["state"] == "queued", "event_state"),
            (event["project_id"] == job["project_id"], "event_project"),
            (event["stream_id"] == job["job_id"], "event_stream_id"),
            (event.get("job_id") == job["job_id"], "event_job_id"),
            (event.get("job_revision") == job["job_revision"], "event_revision"),
        )
        for condition, code in checks:
            if not condition:
                return code
        return None

    def execute(self, jobs, estimates, scheduler, event_factory, revalidate):
        _require(callable(event_factory), "invalid_event_factory")
        _require(callable(revalidate), "invalid_revalidator")
        _require(
            callable(getattr(scheduler, "submit", None)),
            "invalid_scheduler",
        )

        plan, job_map = self._prepare(jobs, estimates)
        blocked = set()
        blocked_items = []
        submitted = []

        for wave in plan["waves"]:
            for job_id in wave["jobs"]:
                job = job_map[job_id]
                if any(dep in blocked for dep in job["depends_on"]):
                    blocked.add(job_id)
                    blocked_items.append({
                        "job_id": job_id,
                        "code": "dependency_blocked",
                    })
                    continue

                # Callback exceptions propagate as infrastructure errors.
                live = revalidate(job)
                live_paths = self._live_allowed(live)
                if live_paths is False:
                    blocked.add(job_id)
                    blocked_items.append({
                        "job_id": job_id,
                        "code": "revalidation_failed",
                    })
                    continue
                read_roots, write_roots = live_paths
                if not self._scope_allowed(
                    job["scope"], read_roots, write_roots
                ):
                    blocked.add(job_id)
                    blocked_items.append({
                        "job_id": job_id,
                        "code": "scope_drift",
                    })
                    continue

                event = event_factory(job)
                code = self._check_event(event, job)
                if code is not None:
                    blocked.add(job_id)
                    blocked_items.append({
                        "job_id": job_id,
                        "code": code,
                    })
                    continue

                # Only coded scheduler rejections block; unknown faults propagate.
                try:
                    scheduler.submit(job, event)
                except Exception as error:
                    code = getattr(error, "code", None)
                    if not (type(code) is str and protocol._id(code)):
                        raise
                    blocked.add(job_id)
                    blocked_items.append({
                        "job_id": job_id,
                        "code": code,
                    })
                    continue
                submitted.append(job_id)

        return {
            "waves": plan["waves"],
            "order": plan["order"],
            "totals": plan["totals"],
            "submitted": tuple(submitted),
            "blocked": tuple(blocked_items),
        }
