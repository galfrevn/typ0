from dataclasses import dataclass
from typing import Dict, Optional, Set, Tuple
from tools.factory.protocol import _id

KINDS = {"invariant", "exception", "answer"}


def _need_id(value: object, name: str) -> None:
    if not _id(value):
        raise ValueError(("id", name))


@dataclass(frozen=True)
class Rule:
    project: str
    rule_id: str
    version: int
    actor: str
    source: str
    field: str
    value: str
    kind: str
    task: Optional[str] = None
    exception_of: Optional[str] = None

    def __post_init__(self) -> None:
        for name in ("project", "rule_id", "actor", "source", "field"):
            _need_id(getattr(self, name), name)
        if self.task is not None:
            _need_id(self.task, "task")
        if self.exception_of is not None:
            _need_id(self.exception_of, "exception_of")
        if (not isinstance(self.version, int) or isinstance(self.version, bool)
                or self.version < 1):
            raise ValueError("version")
        if not isinstance(self.value, str):
            raise ValueError("value")
        _need_id(self.value, "value")
        if self.kind not in KINDS:
            raise ValueError("kind")
        if self.kind == "invariant":
            if self.task is not None or self.exception_of is not None:
                raise ValueError("invariant scope")
        elif self.kind == "answer":
            if self.task is None or self.exception_of is not None:
                raise ValueError("answer scope")
        else:
            if self.task is None or self.exception_of is None:
                raise ValueError("exception scope")


class Policy:
    def __init__(self, project: str, authority, live) -> None:
        _need_id(project, "project")
        if not callable(authority) or not callable(live):
            raise TypeError("callables")
        self.project = project
        self._authority = authority
        self._live = live
        self._by_id: Dict[str, Dict[int, Rule]] = {}
        self._current: Dict[str, int] = {}
        self._suspended: Set[Tuple[str, int]] = set()
        self._binding: Dict[Tuple[str, int], int] = {}

    def put(self, rule: Rule) -> None:
        if not isinstance(rule, Rule):
            raise TypeError("rule")
        if rule.project != self.project:
            raise ValueError("project")
        versions = self._by_id.setdefault(rule.rule_id, {})
        old = versions.get(rule.version)
        if old is not None:
            if old == rule:
                return
            raise ValueError("version replay")
        cur = self._current.get(rule.rule_id, 0)
        if rule.version != cur + 1:
            raise ValueError("version order")
        if self._live(rule) is not True:
            raise ValueError("not live")
        if cur > 0:
            prev = versions[cur]
            if (prev.kind != rule.kind or prev.task != rule.task or
                    prev.field != rule.field or
                    prev.exception_of != rule.exception_of):
                raise ValueError("scope")
            if self._priority(rule) < self._priority(prev):
                raise ValueError("authority downgrade")
        if rule.kind == "exception":
            inv_version = self._current.get(rule.exception_of)
            if inv_version is None:
                raise ValueError("exception target")
            inv = self._by_id[rule.exception_of][inv_version]
            if inv.kind != "invariant" or inv.field != rule.field:
                raise ValueError("exception target")
            self._binding[(rule.rule_id, rule.version)] = inv_version
        versions[rule.version] = rule
        self._current[rule.rule_id] = rule.version

    def contradiction(self, rule_id: str, version: int) -> bool:
        _need_id(rule_id, "rule_id")
        if (not isinstance(version, int) or isinstance(version, bool)
                or version < 1):
            raise ValueError("version")
        if self._current.get(rule_id) != version:
            return False
        self._suspended.add((rule_id, version))
        return True

    def _priority(self, rule: Rule) -> int:
        value = self._authority(rule.actor, rule.source)
        if not isinstance(value, int) or isinstance(value, bool):
            raise TypeError("authority")
        return value

    def _current_for_field(self, field: str):
        out: list = []
        for rid, version in self._current.items():
            rule = self._by_id[rid][version]
            if rule.field == field:
                out.append(rule)
        return out

    def _exception_bound(self, rule: Rule) -> bool:
        bound = self._binding.get((rule.rule_id, rule.version))
        if bound is None:
            return False
        cur = self._current.get(rule.exception_of)
        return cur is not None and cur == bound

    def resolve(self, field: str, task: str) -> Optional[str]:
        _need_id(field, "field")
        _need_id(task, "task")
        live_rules = [r for r in self._current_for_field(field)
                      if self._live(r) is True]
        for rule in live_rules:
            if (rule.rule_id, rule.version) in self._suspended:
                if rule.kind == "invariant":
                    return None
                if (rule.kind == "answer" and rule.task == task):
                    return None
                if (rule.kind == "exception" and rule.task == task and
                        self._exception_bound(rule)):
                    return None
        active = [r for r in live_rules
                  if (r.rule_id, r.version) not in self._suspended]
        invariants = [r for r in active if r.kind == "invariant"]
        exceptions = [r for r in active
                      if r.kind == "exception" and r.task == task
                      and self._exception_bound(r)]
        answers = [r for r in active if r.kind == "answer" and r.task == task]
        prio: Dict[Tuple[str, int], int] = {}

        def p(rule: Rule) -> int:
            key = (rule.rule_id, rule.version)
            if key not in prio:
                prio[key] = self._priority(rule)
            return prio[key]

        effective: list = []
        for inv in invariants:
            ip = p(inv)
            eligible = []
            for exc in exceptions:
                if exc.exception_of == inv.rule_id:
                    ep = p(exc)
                    if ep >= ip:
                        eligible.append((ep, exc.value))
            if eligible:
                top = max(ep for ep, _ in eligible)
                values = {v for ep, v in eligible if ep == top}
                if len(values) > 1:
                    return None
                effective.append((top, next(iter(values))))
            else:
                effective.append((ip, inv.value))
        inv_prio = None
        inv_value = None
        if effective:
            top = max(ip for ip, _ in effective)
            values = {v for ip, v in effective if ip == top}
            if len(values) > 1:
                return None
            inv_prio = top
            inv_value = next(iter(values))
        if not answers:
            return inv_value
        max_ans = max(p(a) for a in answers)
        ans_values = {a.value for a in answers if p(a) == max_ans}
        if len(ans_values) > 1:
            return None
        ans_value = next(iter(ans_values))
        if inv_prio is None:
            return ans_value
        if max_ans > inv_prio:
            return ans_value
        if max_ans < inv_prio:
            return inv_value
        if ans_value != inv_value:
            return None
        return inv_value
