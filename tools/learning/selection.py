"""Local selection engine. No execution."""
from dataclasses import dataclass
from hashlib import sha256
from typing import Callable, FrozenSet, Optional, Sequence, Tuple

ROUTES = frozenset(("generator", "replay", "recipe", "model", "human"))
_MAX_STR = 256
_MAX_CATALOG = 256
_HEX = frozenset("0123456789abcdef")
_QUESTION = "Which selection?"


@dataclass(frozen=True)
class Scope:
    project_id: str
    actor: str
    policy_ref: str
    purpose: str
    object_id: str
    revision: int
    destination: str = "local"


@dataclass(frozen=True)
class Cost:
    total_microusd: int
    risk: int
    latency_ms: int

    def key(self, cid: str) -> Tuple[int, int, int, str]:
        return (self.total_microusd, self.risk, self.latency_ms, cid)


@dataclass(frozen=True)
class Candidate:
    candidate_id: str
    project_id: str
    edit_type: str
    schema: str
    role: str
    version: str
    valid_from: int
    valid_until: int
    permitted_data: FrozenSet[str]
    authority: str
    route: str
    output_digest: str
    cost: Cost
    generator_installed: bool = False
    replay_revalidated: bool = False
    recipe_authorized: bool = False
    model_available: bool = False
    intent: str = ""
    disclosure: Tuple[Tuple[str, str], ...] = ()


@dataclass(frozen=True)
class Request:
    project_id: str
    edit_type: str
    schema: str
    role: str
    version: str
    now: int
    permitted_data: FrozenSet[str]
    authority: str
    scope: Scope
    allow_model: bool = False
    allow_human: bool = False
    offline: bool = False
    approved_fields: FrozenSet[str] = frozenset()


@dataclass(frozen=True)
class Decision:
    route_id: Optional[str]
    route_kind: Optional[str]
    reason: str
    question: Optional[str] = None
    disclosure: Tuple[Tuple[str, str], ...] = ()


def _ok_str(v: object) -> bool:
    return (
        isinstance(v, str)
        and 1 <= len(v) <= _MAX_STR
        and v.isprintable()
    )


def _ok_opt_str(v: object) -> bool:
    return (
        isinstance(v, str)
        and len(v) <= _MAX_STR
        and v.isprintable()
    )


def _ok_digest(v: object) -> bool:
    return (
        isinstance(v, str)
        and len(v) == 64
        and all(ch in _HEX for ch in v)
    )


def _ok_bool(v: object) -> bool:
    return type(v) is bool


def _ok_int(v: object) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and v >= 0


def _valid_request(r: Request) -> bool:
    if not isinstance(r, Request):
        return False
    if not all(_ok_str(x) for x in (
        r.project_id, r.edit_type, r.schema, r.role, r.version, r.authority
    )):
        return False
    if not _ok_int(r.now):
        return False
    if not all(_ok_bool(x) for x in (r.allow_model, r.allow_human, r.offline)):
        return False
    if not isinstance(r.permitted_data, frozenset):
        return False
    if not all(_ok_str(x) for x in r.permitted_data):
        return False
    if not isinstance(r.approved_fields, frozenset):
        return False
    if not all(_ok_str(x) for x in r.approved_fields):
        return False
    if not isinstance(r.scope, Scope):
        return False
    s = r.scope
    if not all(_ok_str(x) for x in (
        s.project_id, s.actor, s.policy_ref, s.purpose, s.object_id,
        s.destination
    )):
        return False
    if not _ok_int(s.revision) or s.revision < 1:
        return False
    if s.project_id != r.project_id:
        return False
    return True


def _valid_candidate(c: Candidate) -> bool:
    if not isinstance(c, Candidate):
        return False
    if not all(_ok_str(x) for x in (
        c.candidate_id, c.project_id, c.edit_type, c.schema, c.role,
        c.version, c.authority
    )):
        return False
    if c.route not in ROUTES:
        return False
    if not _ok_digest(c.output_digest):
        return False
    if not (_ok_int(c.valid_from) and _ok_int(c.valid_until)):
        return False
    if c.valid_from > c.valid_until:
        return False
    if not isinstance(c.permitted_data, frozenset):
        return False
    if not all(_ok_str(x) for x in c.permitted_data):
        return False
    if not isinstance(c.cost, Cost):
        return False
    if not all(_ok_int(x) for x in (
        c.cost.total_microusd, c.cost.risk, c.cost.latency_ms
    )):
        return False
    if not all(_ok_bool(x) for x in (
        c.generator_installed, c.replay_revalidated,
        c.recipe_authorized, c.model_available
    )):
        return False
    if not _ok_opt_str(c.intent):
        return False
    if not isinstance(c.disclosure, tuple):
        return False
    for pair in c.disclosure:
        if not (
            isinstance(pair, tuple) and len(pair) == 2
            and _ok_str(pair[0]) and _ok_str(pair[1])
        ):
            return False
    return True


def _eligible(c: Candidate, r: Request) -> bool:
    if c.project_id != r.project_id:
        return False
    if c.edit_type != r.edit_type:
        return False
    if c.schema != r.schema:
        return False
    if c.role != r.role:
        return False
    if c.version != r.version:
        return False
    if not (c.valid_from <= r.now < c.valid_until):
        return False
    if c.permitted_data != r.permitted_data:
        return False
    if c.authority != r.authority:
        return False
    if c.route == "generator" and not c.generator_installed:
        return False
    if c.route == "replay" and not c.replay_revalidated:
        return False
    if c.route == "recipe" and not c.recipe_authorized:
        return False
    if c.route == "model":
        if r.offline or not r.allow_model or not c.model_available:
            return False
    if c.route == "human" and not r.allow_human:
        return False
    return True


def _put(h: object, data: bytes) -> None:
    h.update(len(data).to_bytes(8, "big"))
    h.update(data)


def _disclosure(r: Request, c: Candidate) -> Tuple[Tuple[str, str], ...]:
    return tuple(sorted({
        (k, v) for k, v in c.disclosure if k in r.approved_fields
    }))


def _decision_id(r: Request, c: Candidate) -> str:
    h = sha256()

    def text(v: str) -> None:
        _put(h, v.encode("utf-8"))

    def num(v: int) -> None:
        _put(h, str(v).encode("ascii"))

    def flag(v: bool) -> None:
        text("1" if v else "0")

    def texts(values: Sequence[str]) -> None:
        num(len(values))
        for value in values:
            text(value)

    def pairs(values: Sequence[Tuple[str, str]]) -> None:
        num(len(values))
        for first, second in values:
            text(first)
            text(second)

    for value in (
        r.project_id, r.edit_type, r.schema, r.role, r.version, r.authority
    ):
        text(value)
    num(r.now)
    flag(r.allow_model)
    flag(r.allow_human)
    flag(r.offline)
    texts(sorted(r.permitted_data))
    texts(sorted(r.approved_fields))
    for value in (
        r.scope.project_id, r.scope.actor, r.scope.policy_ref,
        r.scope.purpose, r.scope.object_id, r.scope.destination
    ):
        text(value)
    num(r.scope.revision)

    for value in (
        c.candidate_id, c.project_id, c.edit_type, c.schema, c.role,
        c.version, c.authority, c.route, c.output_digest, c.intent
    ):
        text(value)
    num(c.valid_from)
    num(c.valid_until)
    num(c.cost.total_microusd)
    num(c.cost.risk)
    num(c.cost.latency_ms)
    flag(c.generator_installed)
    flag(c.replay_revalidated)
    flag(c.recipe_authorized)
    flag(c.model_available)
    texts(sorted(c.permitted_data))
    pairs(_disclosure(r, c))
    return h.hexdigest()


def _authorized(
    authorize: Callable[[Candidate, str, Scope], bool],
    c: Candidate,
    decision_id: str,
    scope: Scope,
) -> bool:
    try:
        return authorize(c, decision_id, scope) is True
    except BaseException:
        return False


def _reduce(candidates: Sequence[Candidate]) -> Sequence[Candidate]:
    best = {}
    for c in candidates:
        key = (c.output_digest, c.intent)
        current = best.get(key)
        if current is None or (
            c.cost.key(c.candidate_id) < current.cost.key(current.candidate_id)
        ):
            best[key] = c
    return list(best.values())


def select(
    request: Request,
    candidates: Sequence[Candidate],
    authorize: Callable[[Candidate, str, Scope], bool],
) -> Decision:
    if not callable(authorize):
        return Decision(None, None, "invalid_input")
    if not _valid_request(request):
        return Decision(None, None, "invalid_input")
    if not isinstance(candidates, (list, tuple)):
        return Decision(None, None, "invalid_input")
    if len(candidates) > _MAX_CATALOG:
        return Decision(None, None, "invalid_input")
    if not all(_valid_candidate(c) for c in candidates):
        return Decision(None, None, "invalid_input")
    if len({c.candidate_id for c in candidates}) != len(candidates):
        return Decision(None, None, "invalid_input")

    eligible = [c for c in candidates if _eligible(c, request)]
    if not eligible:
        return Decision(None, None, "no_match")

    def authorize_all(items: Sequence[Candidate]) -> Sequence[Candidate]:
        accepted = []
        for c in items:
            if _authorized(
                authorize, c, _decision_id(request, c), request.scope
            ):
                accepted.append(c)
        return accepted

    authorized = authorize_all(eligible)
    if not authorized:
        return Decision(None, None, "unauthorized")

    picked = _reduce(authorized)
    if len(picked) > 1:
        authorized = authorize_all(authorized)
        if not authorized:
            return Decision(None, None, "unauthorized")
        picked = _reduce(authorized)
        if len(picked) > 1:
            return Decision(None, None, "conflict", _QUESTION)

    selected = picked[0]
    if not _authorized(
        authorize, selected, _decision_id(request, selected), request.scope
    ):
        return Decision(None, None, "unauthorized")

    return Decision(
        selected.candidate_id,
        selected.route,
        "selected_" + selected.route,
        None,
        _disclosure(request, selected),
    )
