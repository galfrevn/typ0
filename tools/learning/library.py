"""Local export and import of reviewed declarative recipes.

Bounded ASCII schema of inert data only. No execution, shell, or interpreter runs
inside this module. Format and outcome validation is delegated to a host provided
trusted validator callback. Import places data in project bound quarantine and
grants no execution permission. Every read reauthorizes and checks live revocation.
"""

from __future__ import annotations

import hashlib
import json
import re

SCHEMA = "recipe.export.v1"
MAX_BYTES = 65536
MAX_LINES = 1025
MAX_EXAMPLES = 16
MAX_TOKEN = 64
TOP_KEYS = {"schema", "compatibility", "source", "recipe", "examples", "digest"}
EXAMPLE_KEYS = {"id", "lines", "expected", "expected_digest"}
EXAMPLE_INPUT_KEYS = {"id", "lines", "expected"}

FORBIDDEN_CHARS = set("/\\~$`<>{}@%;=[]")
FORBIDDEN_SUBSTRINGS = (
    "http:", "https:", "ftp:", "ws:", "wss:", "file:", "data:", "javascript:", "mailto:",
    "password", "passwd", "secret", "token", "api_key", "apikey", "bearer",
    "private_key", "private key", "authorization", "credential", "ssh-",
    "-----begin", "-----end", "aws_", "access_key",
    "chat", "channel", "slack", "discord", "telegram", "matrix", "irc",
    "direct message", "room:",
    "base64", "hex", "binary", "blob",
)
BASE64_RE = re.compile(r"[A-Za-z0-9+]{32,}={0,2}")


def _is_token(s, limit):
    if not isinstance(s, str):
        return False
    n = len(s)
    if n < 1 or n > limit:
        return False
    for ch in s:
        o = ord(ch)
        if not ((48 <= o <= 57) or (97 <= o <= 122) or ch in ("_", "-")):
            return False
    return True


def _is_name(s):
    if not isinstance(s, str) or not (1 <= len(s) <= 31):
        return False
    if not ("a" <= s[0] <= "z"):
        return False
    for ch in s[1:]:
        if not (("a" <= ch <= "z") or ("0" <= ch <= "9") or ch in ("_", "-")):
            return False
    return True


def _is_ascii_line(s):
    if not isinstance(s, str):
        return False
    for ch in s:
        o = ord(ch)
        if o < 32 or o > 126:
            return False
    return True


def _is_digest(s):
    return (
        isinstance(s, str)
        and len(s) == 64
        and all(("0" <= c <= "9") or ("a" <= c <= "f") for c in s)
    )


def _copy_lines(lines, max_lines, max_bytes):
    if not isinstance(lines, (list, tuple)):
        raise TypeError("lines must be a list")
    if len(lines) > max_lines:
        raise ValueError("too many lines")
    out = []
    total = 0
    for ln in lines:
        if not isinstance(ln, str):
            raise ValueError("line must be str")
        if not _is_ascii_line(ln):
            raise ValueError("non ASCII line")
        total += len(ln)
        out.append(ln)
    total += max(0, len(out) - 1)
    if total > max_bytes:
        raise ValueError("document too large")
    return tuple(out)


def _immutable_lines(lines):
    return tuple(list(lines))


def _header_ok(line):
    parts = line.split("|")
    if len(parts) != 7:
        return False
    if parts[0] != "v1":
        return False
    if parts[1] not in ("insert", "replace"):
        return False
    idx = parts[2]
    if not (1 <= len(idx) <= 3):
        return False
    for c in idx:
        if not ("0" <= c <= "9"):
            return False
    if len(idx) > 1 and idx[0] == "0":
        return False
    if parts[3] not in ("public", "internal"):
        return False
    if not _is_name(parts[4]):
        return False
    if parts[5] not in ("basic", "advanced"):
        return False
    desc = parts[6]
    if not (1 <= len(desc) <= 80):
        return False
    for ch in desc:
        o = ord(ch)
        if o < 32 or o > 126 or ch == "|":
            return False
    if desc.endswith("[commands]") or desc.endswith("[menu]") or desc.endswith("[end]"):
        return False
    return True


def _field_forbidden(s):
    if not isinstance(s, str):
        return True
    if len(s) > MAX_BYTES:
        return True
    for ch in s:
        o = ord(ch)
        if o < 32 or o > 126:
            return True
    if any(ch in FORBIDDEN_CHARS for ch in s):
        return True
    if ".." in s:
        return True
    low = s.lower()
    for sub in FORBIDDEN_SUBSTRINGS:
        if sub in low:
            return True
    if BASE64_RE.search(s):
        return True
    if s in ("[commands]", "[menu]", "[end]"):
        return True
    return False


def _strict_public_content_ok(lines):
    if not isinstance(lines, (list, tuple)):
        return False
    for ln in lines:
        if not isinstance(ln, str):
            return False
        if ln in ("[commands]", "[menu]", "[end]"):
            continue
        parts = ln.split("|")
        for part in parts:
            if _field_forbidden(part):
                return False
    return True


def _v1_body_ok(lines):
    if not isinstance(lines, (list, tuple)):
        return False
    if len(lines) < 3:
        return False
    for ln in lines:
        if not isinstance(ln, str):
            return False
    if lines[0] != "[commands]" or lines[-1] != "[end]":
        return False
    menu_idx = -1
    for i, ln in enumerate(lines):
        if ln == "[commands]":
            if i != 0:
                return False
        elif ln == "[menu]":
            if menu_idx != -1:
                return False
            menu_idx = i
        elif ln == "[end]":
            if i != len(lines) - 1:
                return False
    if not (0 < menu_idx < len(lines) - 1):
        return False
    rows = lines[1:menu_idx]
    if len(rows) > 256:
        return False
    names = set()
    aliases = set()
    for row in rows:
        parts = row.split("|")
        if len(parts) != 4:
            return False
        name = parts[0]
        alias = parts[1]
        if not _is_name(name):
            return False
        if name in names or name in aliases:
            return False
        names.add(name)
        if alias != "":
            if not _is_name(alias):
                return False
            if alias in aliases or alias in names:
                return False
            aliases.add(alias)
        for part in parts:
            if part in ("[commands]", "[menu]", "[end]"):
                return False
    menu_rows = lines[menu_idx + 1:-1]
    last = -1
    row_count = len(rows)
    for mr in menu_rows:
        if len(mr) == 0 or len(mr) > 3:
            return False
        if not all("0" <= c <= "9" for c in mr):
            return False
        if len(mr) > 1 and mr[0] == "0":
            return False
        val = int(mr)
        if val >= row_count:
            return False
        if val <= last:
            return False
        last = val
    return True


def _v1_document_ok(lines):
    if not isinstance(lines, (list, tuple)):
        return False
    if len(lines) < 4:
        return False
    if not isinstance(lines[0], str) or not _header_ok(lines[0]):
        return False
    return _v1_body_ok(lines[1:])


def _check_outcome(expected):
    if not isinstance(expected, str):
        raise ValueError("expected must be str")
    try:
        raw = expected.encode("ascii")
    except UnicodeEncodeError:
        raise ValueError("non ASCII expected")
    if len(raw) > MAX_BYTES:
        raise ValueError("expected too large")
    if expected == "abstain\n" or expected == "unchanged\n":
        return _digest({"expected": expected})
    prefix = "proposed\n"
    if expected.startswith(prefix):
        body = expected[len(prefix):]
        if not body.endswith("\n"):
            raise ValueError("proposed body must end with newline")
        inner = body[:-1]
        body_lines = inner.split("\n") if inner != "" else []
        if not _v1_body_ok(body_lines):
            raise ValueError("bad proposed body")
        if not _strict_public_content_ok(body_lines):
            raise ValueError("forbidden proposed content")
        return _digest({"expected": expected})
    raise ValueError("bad outcome")


def _digest(obj):
    raw = json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")
    return hashlib.sha256(raw).hexdigest()


def _package_bytes(payload):
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")
    return len(raw)


def _check_compat(compatibility):
    if not isinstance(compatibility, dict) or set(compatibility.keys()) != {"format"}:
        raise ValueError("compatibility shape")
    if not _is_token(compatibility["format"], 16):
        raise ValueError("compatibility format")
    return {"format": compatibility["format"]}


def _check_source(source):
    if not isinstance(source, dict) or set(source.keys()) != {"kind", "ref"}:
        raise ValueError("source shape")
    if source["kind"] not in ("human_reviewed", "imported_reviewed"):
        raise ValueError("source kind")
    if not _is_token(source["ref"], MAX_TOKEN):
        raise ValueError("source ref")
    return {"kind": source["kind"], "ref": source["ref"]}


def _copy_payload(p):
    return {
        "schema": p["schema"],
        "compatibility": {"format": p["compatibility"]["format"]},
        "source": {"kind": p["source"]["kind"], "ref": p["source"]["ref"]},
        "recipe": list(p["recipe"]),
        "examples": [
            {
                "id": e["id"],
                "lines": list(e["lines"]),
                "expected": e["expected"],
                "expected_digest": e["expected_digest"],
            }
            for e in p["examples"]
        ],
        "digest": p["digest"],
    }


def _normalize_payload(p):
    if not isinstance(p, dict):
        raise TypeError("payload must be dict")
    if set(p.keys()) != TOP_KEYS:
        raise ValueError("payload shape")
    schema = p["schema"]
    if not isinstance(schema, str):
        raise ValueError("schema")
    compat = _check_compat(p["compatibility"])
    source = _check_source(p["source"])
    recipe = _copy_lines(p["recipe"], MAX_LINES, MAX_BYTES)
    exs = p["examples"]
    if not isinstance(exs, (list, tuple)) or len(exs) < 1 or len(exs) > MAX_EXAMPLES:
        raise ValueError("examples")
    ex_out = []
    ex_ids = set()
    for ex in exs:
        if not isinstance(ex, dict) or set(ex.keys()) != EXAMPLE_KEYS:
            raise ValueError("example shape")
        eid = ex["id"]
        if not _is_token(eid, MAX_TOKEN):
            raise ValueError("example id")
        if eid in ex_ids:
            raise ValueError("duplicate example id")
        ex_ids.add(eid)
        lines = _copy_lines(ex["lines"], MAX_LINES, MAX_BYTES)
        expected = ex["expected"]
        if not isinstance(expected, str):
            raise ValueError("expected")
        stored_expected_digest = ex["expected_digest"]
        if not _is_digest(stored_expected_digest):
            raise ValueError("expected digest shape")
        expected_digest = _check_outcome(expected)
        if expected_digest != stored_expected_digest:
            raise ValueError("expected digest mismatch")
        ex_out.append({
            "id": eid,
            "lines": lines,
            "expected": expected,
            "expected_digest": expected_digest,
        })
    d = p["digest"]
    if not _is_digest(d):
        raise ValueError("digest shape")
    return {
        "schema": schema,
        "compatibility": compat,
        "source": source,
        "recipe": recipe,
        "examples": ex_out,
        "digest": d,
    }


def _check_payload(norm):
    if norm["schema"] != SCHEMA:
        raise ValueError("schema")
    if not _v1_document_ok(norm["recipe"]):
        raise ValueError("recipe format")
    if not _strict_public_content_ok(norm["recipe"]):
        raise ValueError("recipe content")
    for ex in norm["examples"]:
        if not _v1_document_ok(ex["lines"]):
            raise ValueError("example format")
        if not _strict_public_content_ok(ex["lines"]):
            raise ValueError("example content")
    body = {k: v for k, v in norm.items() if k != "digest"}
    if _digest(body) != norm["digest"]:
        raise ValueError("digest mismatch")
    if _package_bytes(norm) > MAX_BYTES:
        raise ValueError("package too large")


class Quarantined:
    """Inert quarantined record bound to a receiving project. Grants no execution permission."""

    __slots__ = ("_payload_json", "_digest", "_project_id", "_tenant_id", "_exchange")

    def __init__(self, payload, digest, project_id, tenant_id=None):
        if tenant_id is not None and not _is_token(tenant_id, MAX_TOKEN):
            raise ValueError("tenant id")
        self._payload_json = json.dumps(
            payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True
        )
        self._digest = digest
        self._project_id = project_id
        self._tenant_id = tenant_id
        self._exchange = None

    @property
    def digest(self):
        return self._digest

    @property
    def project_id(self):
        return self._project_id

    @property
    def tenant_id(self):
        return self._tenant_id

    @property
    def state(self):
        return "quarantined"


def export_recipe(*, recipe_lines, examples, compatibility, source,
                  validator, approve_examples, host_confirm):
    """Build and release a bounded export payload.

    validator(lines, expected) -> True validates the v1 document format. For the
    recipe expected is None. For examples the validator must execute local checks
    and compare the declared expected outcome. approve_examples(example_digest)
    -> True confirms each example digest including its expected outcome digest.
    host_confirm(package_digest) -> True confirms release of the exact payload.
    """
    if not (callable(validator) and callable(approve_examples) and callable(host_confirm)):
        raise TypeError("callbacks required")

    recipe_copy = _copy_lines(recipe_lines, MAX_LINES, MAX_BYTES)
    if not _v1_document_ok(recipe_copy):
        raise ValueError("recipe format")
    if not _strict_public_content_ok(recipe_copy):
        raise ValueError("recipe content")
    if validator(_immutable_lines(recipe_copy), None) is not True:
        raise ValueError("validator rejected recipe")

    if not isinstance(examples, (list, tuple)) or len(examples) < 1 or len(examples) > MAX_EXAMPLES:
        raise ValueError("examples")
    ex_internal = []
    ex_ids = set()
    for ex in examples:
        if not isinstance(ex, dict) or set(ex.keys()) != EXAMPLE_INPUT_KEYS:
            raise ValueError("example shape")
        eid = ex["id"]
        if not _is_token(eid, MAX_TOKEN):
            raise ValueError("example id")
        if eid in ex_ids:
            raise ValueError("duplicate example id")
        ex_ids.add(eid)
        elines = _copy_lines(ex["lines"], MAX_LINES, MAX_BYTES)
        if not _v1_document_ok(elines):
            raise ValueError("example format")
        if not _strict_public_content_ok(elines):
            raise ValueError("example content")
        expected = ex["expected"]
        if not isinstance(expected, str):
            raise ValueError("expected")
        expected_digest = _check_outcome(expected)
        if validator(_immutable_lines(elines), expected) is not True:
            raise ValueError("validator rejected example")
        ed = _digest({
            "id": eid,
            "lines": list(elines),
            "expected_digest": expected_digest,
        })
        if approve_examples(ed) is not True:
            raise ValueError("example not approved")
        ex_internal.append({
            "id": eid,
            "lines": elines,
            "expected": expected,
            "expected_digest": expected_digest,
        })

    comp = _check_compat(compatibility)
    src = _check_source(source)
    body = {
        "schema": SCHEMA,
        "compatibility": comp,
        "source": src,
        "recipe": recipe_copy,
        "examples": ex_internal,
    }
    d = _digest(body)
    preview = dict(body)
    preview["digest"] = d
    if _package_bytes(preview) > MAX_BYTES:
        raise ValueError("package too large")
    if host_confirm(d) is not True:
        raise PermissionError("release not confirmed")

    if _digest(body) != d:
        raise ValueError("payload changed during callback")
    if _package_bytes(preview) > MAX_BYTES:
        raise ValueError("package too large")
    if not _v1_document_ok(recipe_copy) or not _strict_public_content_ok(recipe_copy):
        raise ValueError("recipe changed")
    for ex in ex_internal:
        if not _v1_document_ok(ex["lines"]) or not _strict_public_content_ok(ex["lines"]):
            raise ValueError("example changed")
        if _check_outcome(ex["expected"]) != ex["expected_digest"]:
            raise ValueError("expected changed")

    return {
        "schema": SCHEMA,
        "compatibility": {"format": comp["format"]},
        "source": {"kind": src["kind"], "ref": src["ref"]},
        "recipe": list(recipe_copy),
        "examples": [
            {
                "id": e["id"],
                "lines": list(e["lines"]),
                "expected": e["expected"],
                "expected_digest": e["expected_digest"],
            }
            for e in ex_internal
        ],
        "digest": d,
    }


def import_recipe(payload, *, project_id, validator, compatibility_local,
                  receiving_review, host_confirm, tenant_id=None):
    """Revalidate and place a payload in project bound quarantine.

    Requires local compatibility, exact digest confirmation, separate receiving
    review, and local validation of the recipe and every example outcome.
    """
    if not (callable(validator) and callable(receiving_review) and callable(host_confirm)):
        raise TypeError("callbacks required")
    if not _is_token(project_id, MAX_TOKEN):
        raise ValueError("project id")
    if tenant_id is not None and not _is_token(tenant_id, MAX_TOKEN):
        raise ValueError("tenant id")

    norm = _normalize_payload(payload)
    _check_payload(norm)
    stored = norm["digest"]
    local = _check_compat(compatibility_local)
    if local != norm["compatibility"]:
        raise ValueError("incompatible")
    if _package_bytes(norm) > MAX_BYTES:
        raise ValueError("package too large")

    if receiving_review(stored) is not True:
        raise PermissionError("receiving review denied")
    if host_confirm(stored) is not True:
        raise PermissionError("release not confirmed")
    if validator(_immutable_lines(norm["recipe"]), None) is not True:
        raise ValueError("local validator rejected recipe")
    for ex in norm["examples"]:
        if validator(_immutable_lines(ex["lines"]), ex["expected"]) is not True:
            raise ValueError("local validator rejected example")

    _check_payload(norm)
    if _package_bytes(norm) > MAX_BYTES:
        raise ValueError("package too large")
    return Quarantined(norm, stored, project_id, tenant_id=tenant_id)


def read_quarantined(record, *, project_id, model_id, authorize, is_revoked,
                     tenant_id=None):
    """Read quarantined data only after per read authorization and live revocation check."""
    if not isinstance(record, Quarantined):
        raise TypeError("record")
    if not (callable(authorize) and callable(is_revoked)):
        raise TypeError("callbacks required")
    if not _is_token(project_id, MAX_TOKEN):
        raise ValueError("project id")
    if not _is_token(model_id, MAX_TOKEN):
        raise ValueError("model id")
    if tenant_id is not None and not _is_token(tenant_id, MAX_TOKEN):
        raise ValueError("tenant id")
    if project_id != record._project_id:
        raise PermissionError("project mismatch")
    if record._tenant_id != tenant_id:
        raise PermissionError("tenant mismatch")
    if record._exchange is not None and record._exchange[0] != model_id:
        raise PermissionError("model mismatch")

    d = record._digest
    if is_revoked(d, project_id, model_id) is not False:
        raise PermissionError("revocation check failed")
    if authorize(d, project_id, model_id) is not True:
        raise PermissionError("not authorized")

    norm = _normalize_payload(json.loads(record._payload_json))
    _check_payload(norm)
    if norm["digest"] != d:
        raise ValueError("payload tampered")
    if _package_bytes(norm) > MAX_BYTES:
        raise ValueError("package too large")
    result = _copy_payload(norm)
    if is_revoked(d, project_id, model_id) is not False:
        raise PermissionError("revocation check failed after authorization")
    return result
