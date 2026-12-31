import hashlib

_OP_REPLACEMENTS = {
    "insert": (
        b'    let op = "insert"\n'
        b'    if cp[1] != "insert" { return fail_out() }\n'
    ),
    "replace": (
        b'    let op = "replace"\n'
        b'    if cp[1] != "replace" { return fail_out() }\n'
    ),
}

_OLD_OP_LINES = (
    b"    let op = cp[1].clone()\n"
    b'    if op != "insert" && op != "replace" { return fail_out() }\n'
)

_PIN_FIELDS = (
    "template_digest",
    "output_binary",
    "inputs",
    "compiler",
    "operation",
    "policy",
    "sandbox",
    "platform",
    "workload",
)

_HEX = "0123456789abcdefABCDEF"


def _is_hex64(s):
    return isinstance(s, str) and len(s) == 64 and all(c in _HEX for c in s)


def export(template: bytes, expected_sha256: str, operation: str) -> bytes:
    if not isinstance(template, bytes):
        raise TypeError("template must be bytes")
    if not isinstance(expected_sha256, str) or len(expected_sha256) != 64:
        raise ValueError("bad expected digest")
    if operation not in _OP_REPLACEMENTS:
        raise ValueError("unsupported operation")

    expected = expected_sha256.lower()
    actual = hashlib.sha256(template).hexdigest()
    if actual != expected:
        raise ValueError("template digest mismatch")

    if template.count(_OLD_OP_LINES) != 1:
        raise ValueError("unexpected template layout")

    replacement = _OP_REPLACEMENTS[operation]
    result = template.replace(_OLD_OP_LINES, replacement, 1)

    if result.count(replacement) != 1:
        raise ValueError("specialization missing")
    return result


def choose_native(evidence: dict) -> bool:
    if not isinstance(evidence, dict):
        return False
    if evidence.get("equal_output") is not True:
        return False
    if evidence.get("equal_rejection") is not True:
        return False

    pin = evidence.get("pin")
    observed = evidence.get("observed")
    if not isinstance(pin, dict) or not isinstance(observed, dict):
        return False

    for field in _PIN_FIELDS:
        pinned = pin.get(field)
        obs = observed.get(field)
        if not isinstance(pinned, str) or not pinned:
            return False
        if not isinstance(obs, str) or not obs:
            return False
        if obs != pinned:
            return False
        if field in ("template_digest", "output_binary") and not _is_hex64(pinned):
            return False

    op = pin.get("operation")
    if op not in _OP_REPLACEMENTS:
        return False

    use_count = evidence.get("use_count")
    if not isinstance(use_count, int) or isinstance(use_count, bool) or use_count <= 0:
        return False

    build_cost_ns = evidence.get("build_cost_ns")
    runtime_ns = evidence.get("runtime_ns")
    reference_runtime_ns = evidence.get("reference_runtime_ns")
    for value in (build_cost_ns, runtime_ns, reference_runtime_ns):
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            return False
    if reference_runtime_ns == 0:
        return False

    now_ns = evidence.get("now_ns")
    expiry_ns = evidence.get("expiry_ns")
    if not isinstance(now_ns, int) or isinstance(now_ns, bool) or now_ns < 0:
        return False
    if not isinstance(expiry_ns, int) or isinstance(expiry_ns, bool) or expiry_ns < 0:
        return False
    if now_ns >= expiry_ns:
        return False

    native_total = build_cost_ns + use_count * runtime_ns
    interp_total = use_count * reference_runtime_ns
    gain_ok = native_total * 10 <= interp_total * 9
    distribution_only = evidence.get("distribution_only_authorized") is True
    if not gain_ok and not distribution_only:
        return False

    return True
