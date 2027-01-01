from dataclasses import dataclass
from typing import Optional
from tools.factory import composition, trees, verdict
from . import commands


@dataclass(frozen=True)
class Recipe:
    """Recipe proposal.

    expected_contract is a mandatory HOST monotonic immutable generation
    token, for example binding revision and digest, and is never reused after
    a content restore.
    """

    target: str
    fields: tuple
    expected_contract: str


@dataclass(frozen=True)
class Evidence:
    status: str
    reason: str
    recipe_identity: Optional[tuple] = None
    factory_identity: Optional[tuple] = None
    combined_identity: Optional[tuple] = None
    byte_effect_ok: bool = False
    standalone_factory_ok: bool = False
    memory_ok: bool = False
    delivery_ok: bool = False
    contract_ok: bool = False
    base_ok: bool = False
    build: Optional[trees.Build] = None


def _call(fn, *args):
    try:
        return True, fn(*args)
    except Exception:
        return False, None


def _is_true(fn, *args):
    ok, v = _call(fn, *args)
    return ok and v is True


def _contract_ok(contract, expected):
    ok, v = _call(contract)
    return ok and type(v) is str and v == expected


def _read_base(reader):
    ok, v = _call(reader)
    if not ok or type(v) is not tuple:
        return False, None
    try:
        if any(
            type(it) is not tuple
            or len(it) != 2
            or type(it[0]) is not str
            or type(it[1]) is not bytes
            for it in v
        ):
            return False, None
        if tuple(sorted(dict(v).items())) != v:
            return False, None
    except Exception:
        return False, None
    return True, v


def _same_base(reader, expected):
    ok, v = _read_base(reader)
    return ok and v == expected


def combine(
    *,
    base_reader,
    contract,
    request,
    factory_build,
    memory_approval,
    delivery_approval,
    interpreter,
    verify_one,
    verify_combined,
):
    """Compose a proposed recipe with a factory build into a combined build.

    Public signature and Recipe fields are preserved. The standalone factory
    verification is captured with the base unchanged and before the memory
    approval gate so that standalone evidence survives a memory contract
    that was already changed when this call was entered. The interpreter is
    never invoked when the contract has changed. The memory approval is
    called with the request and the delivery approval is called with the
    exact combined identity. The contract and base are rechecked after the
    delivery callback. A single live() helper, combining contract, base and
    memory checks, is used across the verification callbacks and after the
    gate that guards the final acceptance. The memory approval is a pure
    repeatable live grant lookup, not a user or model interaction.

    Contract reads are side effect free. Revocations are serialized until
    actual delivery. All callbacks are pure repeatable reads. The contract,
    base, and memory are rechecked after the final base read, with memory
    checked last.
    """
    recipe_identity = None
    factory_identity = None
    combined_identity = None
    byte_effect_ok = False
    standalone_factory_ok = False
    memory_ok = False
    delivery_ok = False
    contract_ok = False
    base_ok = False
    base_ref = None
    stored = None

    def fail(status, reason):
        return Evidence(
            status,
            reason,
            recipe_identity,
            factory_identity,
            combined_identity,
            byte_effect_ok,
            standalone_factory_ok,
            memory_ok,
            delivery_ok,
            contract_ok,
            base_ok,
            None,
        )

    for fn in (
        base_reader,
        contract,
        memory_approval,
        delivery_approval,
        interpreter,
        verify_one,
        verify_combined,
    ):
        if not callable(fn):
            return fail("refused", "callback")
    if type(request) is not Recipe:
        return fail("refused", "request")
    if type(request.target) is not str:
        return fail("refused", "request")
    if type(request.fields) is not tuple or len(request.fields) != 5:
        return fail("refused", "request")
    if (
        type(request.expected_contract) is not str
        or not request.expected_contract
    ):
        return fail("refused", "contract_expected")
    expected = request.expected_contract
    if type(factory_build) is not trees.Build:
        return fail("refused", "factory")
    ident = factory_build.identity
    if type(ident) is not tuple or len(ident) != 10:
        return fail("refused", "factory")
    if any(type(x) is not str for x in ident):
        return fail("refused", "factory")
    factory_identity = ident

    def live():
        if not _same_base(base_reader, base_ref):
            return False
        if not _contract_ok(contract, expected):
            return False
        return _is_true(memory_approval, request)

    def gate():
        nonlocal contract_ok, base_ok
        if not _same_base(base_reader, base_ref):
            base_ok = False
            return fail("indeterminate", "base")
        if not _contract_ok(contract, expected):
            contract_ok = False
            return fail("indeterminate", "contract")
        return None

    def gate_base():
        nonlocal base_ok
        if not _same_base(base_reader, base_ref):
            base_ok = False
            return fail("indeterminate", "base")
        return None

    ok, base_ref = _read_base(base_reader)
    if not ok:
        return fail("indeterminate", "base")
    base_ok = True
    if (e := gate_base()):
        return e
    if trees.reproduce(base_ref, factory_build) is not True:
        return fail("refused", "factory_reproduce")
    if (e := gate_base()):
        return e
    try:
        stored = verify_one(factory_build)
    except Exception:
        return fail("refused", "factory_verify")
    if (e := gate_base()):
        return e
    if not (
        type(stored) is verdict.Result
        and stored.outcome == "success"
        and type(stored.identity) is tuple
        and stored.identity == factory_build.identity
    ):
        return fail("refused", "factory_verify")
    standalone_factory_ok = True
    contract_ok = True
    if (e := gate()):
        return e
    if not _is_true(memory_approval, request):
        return fail("refused", "memory")
    memory_ok = True
    if (e := gate()):
        return e
    target = request.target
    fields = request.fields
    base_map = dict(base_ref)
    if target not in base_map:
        return fail("refused", "target")
    base_content = base_map[target]
    try:
        status, revised = commands.register(base_content, *fields)
    except Exception:
        return fail("refused", "register")
    if status == "proposed":
        if type(revised) is bytes:
            expected_bytes = b"proposed\n" + revised
        else:
            expected_bytes = None
    elif status in ("unchanged", "abstain") and revised is None:
        expected_bytes = status.encode("ascii") + b"\n"
    else:
        expected_bytes = None
    if expected_bytes is None:
        return fail("refused", "register")
    if (e := gate()):
        return e
    try:
        output = interpreter(base_content, fields)
    except Exception:
        return fail("refused", "interpreter")
    if (e := gate()):
        return e
    if type(output) is not bytes or output != expected_bytes:
        return fail("refused", "interpreter")
    if (e := gate()):
        return e
    if status in ("abstain", "unchanged"):
        byte_effect_ok = True
        return fail("refused", status)
    if status != "proposed":
        return fail("refused", "status")
    paths = frozenset((target,))
    hunks = ((target, 0, base_content, revised, "deliver"),)
    head, destination, policy, verifier = factory_identity[:4]
    try:
        recipe_build = trees.build(
            base_ref,
            paths,
            hunks,
            (),
            head=head,
            destination=destination,
            policy=policy,
            verifier=verifier,
        )
    except Exception:
        return fail("refused", "build")
    recipe_identity = recipe_build.identity
    try:
        delivered = dict(recipe_build.delivery).get(target)
    except Exception:
        return fail("refused", "build")
    if delivered != revised:
        return fail("refused", "byte_effect")
    byte_effect_ok = True

    def verify_one_cb(build):
        if not live():
            return verdict.Result("indeterminate", None, "live")
        if (
            build is factory_build
            and standalone_factory_ok
            and stored is not None
            and build.identity == factory_identity
            and trees.reproduce(base_ref, build) is True
        ):
            res = stored
        else:
            try:
                res = verify_one(build)
            except Exception:
                res = verdict.Result("indeterminate", None, "verify_one")
        if not live():
            return verdict.Result("indeterminate", None, "live")
        return res

    def verify_combined_cb(build):
        if not live():
            return verdict.Result("indeterminate", None, "live")
        try:
            res = verify_combined(build)
        except Exception:
            return verdict.Result("indeterminate", None, "verify_combined")
        if not live():
            return verdict.Result("indeterminate", None, "live")
        return res

    try:
        outcome = composition.compose(
            base_ref,
            (recipe_build, factory_build),
            verify_one=verify_one_cb,
            verify_combined=verify_combined_cb,
            live=live,
        )
    except Exception:
        return fail("indeterminate", "compose")
    if (e := gate()):
        return e
    if type(outcome) is not composition.Outcome:
        return fail("indeterminate", "compose")
    if outcome.status != "success":
        st = "refused"
        if type(outcome.status) is str and outcome.status in (
            "refused",
            "conflict",
        ):
            st = outcome.status
        return fail(st, outcome.reason or "compose")
    combined = outcome.build
    if type(combined) is not trees.Build:
        return fail("refused", "compose")
    combined_identity = combined.identity
    if type(combined_identity) is not tuple or len(combined_identity) != 10:
        return fail("refused", "identity")
    if any(type(x) is not str for x in combined_identity):
        return fail("refused", "identity")
    if combined_identity[:4] != factory_identity[:4]:
        return fail("refused", "identity")
    if recipe_build.identity != recipe_identity:
        return fail("refused", "identity")
    if factory_build.identity != factory_identity:
        return fail("refused", "identity")
    if not live():
        if not _same_base(base_reader, base_ref):
            base_ok = False
            return fail("indeterminate", "base")
        if not _contract_ok(contract, expected):
            contract_ok = False
            return fail("indeterminate", "contract")
        memory_ok = False
        return fail("refused", "memory")
    if not _is_true(delivery_approval, combined_identity):
        delivery_ok = False
        return fail("refused", "delivery")
    if (e := gate()):
        return e
    if not _is_true(memory_approval, request):
        memory_ok = False
        return fail("refused", "memory")
    memory_ok = True
    delivery_ok = True
    contract_ok = True
    base_ok = True
    return Evidence(
        "success",
        "",
        recipe_identity,
        factory_identity,
        combined_identity,
        byte_effect_ok,
        standalone_factory_ok,
        memory_ok,
        delivery_ok,
        contract_ok,
        base_ok,
        combined,
    )
