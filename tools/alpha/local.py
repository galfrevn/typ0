#!/usr/bin/python3 -IBS
"""Installable terminal-v1 host for exact local project routes.

Setup
-----
Install this file as ROOT/tools/alpha/local.py, terminal.py as
ROOT/tools/alpha/terminal.py, learning modules under ROOT/tools/learning,
and product under ROOT/tools/factory/product.py, outside all projects. Run
under isolated Python without bytecode, for example:

    python3 -I -B ROOT/tools/alpha/local.py init-capture /canonical/project
    python3 -I -B ROOT/tools/alpha/local.py init-versions /canonical/project 2000000000

Point AGENT_CONTROL at an executable wrapper outside projects that invokes
python3 -I -B ROOT/tools/alpha/local.py with the received arguments, or
adjust the shebang. The host derives ROOT from its own real path, bootstraps
sys.path with that ROOT only, and imports trusted modules from tools. It never
searches upward and never reads project code or credentials.

Policy file
-----------
The single admin file is $HOME/.agent-control/private.json. HOME must be an
absolute path. The .agent-control directory must be owned by the user and have
no group or other permissions. private.json must be a regular user-owned file
with mode 0600, one link, no symlink, and at most 1 MiB of UTF-8 JSON.
Duplicate keys, NaN, Infinity, excessive depth, and excessive node counts are
rejected.

The top level has exactly version (integer 1) and routes (a nonempty list).
Each route has exactly: cwd, dev, ino, actor, project, components, capture,
grants, plus the conditional fields below. cwd is a canonical absolute path.
dev and ino pin that directory. actor and project are explicit identifiers.
components is a nonempty unique subset of alerts and memory. capture is an
absolute private database path.

When alerts is present, alerts_root is an absolute private directory path and
alerts_evidence maps an identifier to an object with exactly: before and after
(base64 strings of real bytes), visibility (printable ASCII string), and
contract_version (identifier). When alerts is absent, neither field is allowed.

When memory is present, versions is an absolute private database path and
memory_evidence maps keys effect, version, proposal, copy, and generation to
objects and optional observe to an object. observe maps a reference to
exactly version_id, before, after, protected_before, protected_after, name,
category, description, visibility (public or internal), and position. before
and after are standard canonical base64 of 1 to 65536 bytes each.
protected_before and protected_after are lowercase stamps matching SHA-256 of
protected artifacts from an independent host.
effect maps a reference to an explicit effect object with kind
(accepted or corrected), fact_id, sample (a four-item list for accepted effects),
and optional empty withdrawn. Nonempty withdrawn is rejected. version maps a
version id to: version_id, digest, schema_ref, author, policy_ref, epoch,
cutoff, expires. proposal maps a decision id to: decision_id, version_id,
version_digest, decision_digest, reviewer, grantee, expires_at, control_ref,
predecessor_ref, candidate_cost, control_cost, predecessor_cost, preserved
(must be true). copy maps a decision id to: decision_id, version_id,
version_digest, decision_digest, reviewer, grantee, expires_at. generation maps
a version id to: version_id, generation, version_digest, decision_digest.
When memory is absent, versions and memory_evidence are not allowed.

Each grants item is either:
  high: scope, purpose, project, actor, reference, digest, expires
  low: scope, purpose, object, actor, expires
High grants bind the exact action, project, actor, reference, and canonical
SHA-256 digest. Low grants bind the exact purpose, object, and actor, and their
expires value must cover the requested object expiry. Every grant must be
active. No wildcard or cross-purpose grant exists. High and low grants are
independent. The policy file is re-read before requests and authorization;
any content or permission change denies the operation. Route cwd must match
exactly and retain its dev and inode pins. Routes are rejected when policy,
storage, or trusted directories are inside a project, persistent storage
aliases across routes, or route roots overlap.

Every configured project pin must match its live directory even when the
route is inactive. Hardlinked private files are refused. Guards cover only
existing identities, and new files are rechecked when opened. Ancestors must
remain stable.

Use components ["alerts"] and omit the memory fields for an alerts-only
profile. In that profile Versions and Memory are neither imported nor
initialized. Capture and Versions files must already exist for serving and are
created only by the explicit init-capture and init-versions subcommands.
"""

import sys

if not sys.flags.isolated or not sys.dont_write_bytecode:
    raise SystemExit(2)

import base64
import hashlib
import json
import math
import os
import stat
import time
from types import MappingProxyType


_real = os.path.realpath(__file__)
if (os.path.basename(_real) != "local.py" or
        os.path.basename(os.path.dirname(_real)) != "alpha" or
        os.path.basename(os.path.dirname(os.path.dirname(_real))) != "tools"):
    raise SystemExit(2)
_TRUSTED_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(_real)))
if not os.path.isdir(os.path.join(_TRUSTED_ROOT, "tools")):
    raise SystemExit(2)
if "" in sys.path:
    sys.path.remove("")
if _TRUSTED_ROOT in sys.path:
    sys.path.remove(_TRUSTED_ROOT)
sys.path.insert(0, _TRUSTED_ROOT)

from tools.alpha.terminal import serve, _ancestors_safe  # noqa: E402

_CONFIG_MAX = 1024 * 1024
_MAX_JSON_DEPTH = 32
_MAX_JSON_NODES = 20000
_MAX_ROUTES = 256
_MAX_GRANTS = 4096
_MAX_EVIDENCE = 4096
_MAX_STRING = _CONFIG_MAX
_MAX_ID = 256
_MAX_TOKEN = 128
_MAX_ASCII = 1024

_BIDI = frozenset((
    0x061C, 0x200E, 0x200F,
    0x202A, 0x202B, 0x202C, 0x202D, 0x202E,
    0x2066, 0x2067, 0x2068, 0x2069,
))

_HEX = frozenset("0123456789abcdef")
_TOKEN_CHARS = frozenset(
    "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.:-"
)


def _unsafe(value, allow_lf=False):
    for ch in value:
        code = ord(ch)
        if allow_lf and code == 0x0A:
            continue
        if code < 0x20 or code == 0x7F or 0x80 <= code <= 0x9F:
            return True
        if 0xD800 <= code <= 0xDFFF or code in _BIDI:
            return True
    return False


def _id_ok(value):
    if not isinstance(value, str) or not (1 <= len(value) <= _MAX_ID):
        return False
    if _unsafe(value):
        return False
    for ch in value:
        code = ord(ch)
        if code < 0x21 or code > 0x7E or ch in "/\\":
            return False
    return True


def _token_ok(value):
    if not isinstance(value, str) or not (1 <= len(value) <= _MAX_TOKEN):
        return False
    return all(ch in _TOKEN_CHARS for ch in value)


def _ascii_text(value):
    if not isinstance(value, str) or len(value) > _MAX_ASCII:
        return False
    for ch in value:
        code = ord(ch)
        if code < 0x20 or code > 0x7E:
            return False
    return True


def _digest_ok(value):
    return (
        isinstance(value, str)
        and len(value) == 64
        and all(ch in _HEX for ch in value)
    )


def _num(value):
    if type(value) is int:
        return True
    if type(value) is float:
        return math.isfinite(value)
    return False


def _positive_num(value):
    return _num(value) and value > 0


def _uint(value):
    return type(value) is int and value >= 0


def _valid_abs_path(value):
    if not isinstance(value, str) or not value:
        return False
    if _unsafe(value):
        return False
    if not os.path.isabs(value) or value.startswith("//"):
        return False
    try:
        if os.path.normpath(value) != value:
            return False
        if os.path.realpath(value) != value:
            return False
    except Exception:
        return False
    return True


def _b64decode(value):
    if not isinstance(value, str):
        raise ValueError("invalid base64")
    try:
        raw = value.encode("ascii")
    except Exception:
        raise ValueError("invalid base64")
    return base64.b64decode(raw, validate=True)


def _pairs_no_dup(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate key")
        result[key] = value
    return result


def _reject_constant(_value):
    raise ValueError("non-finite number")


def _json_bounds(value, depth, count):
    if depth > _MAX_JSON_DEPTH:
        raise ValueError("json too deep")
    count[0] += 1
    if count[0] > _MAX_JSON_NODES:
        raise ValueError("json too large")
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str) or len(key) > _MAX_STRING:
                raise ValueError("invalid key")
            _json_bounds(item, depth + 1, count)
    elif isinstance(value, list):
        for item in value:
            _json_bounds(item, depth + 1, count)
    elif isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("non-finite number")
    elif isinstance(value, str):
        if len(value) > _MAX_STRING:
            raise ValueError("string too long")


def _config_paths():
    home = os.environ.get("HOME")
    if (not isinstance(home, str) or not home or
            not os.path.isabs(home) or _unsafe(home)):
        raise PermissionError("denied")
    home = os.path.normpath(home)
    base = os.path.join(home, ".agent-control")
    config = os.path.join(base, "private.json")
    return base, config


def _read_config_raw():
    try:
        base, config = _config_paths()
        st = os.lstat(base)
        if (stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode) or st.st_uid != os.geteuid() or
                (stat.S_IMODE(st.st_mode) & 0o077)):
            raise PermissionError("denied")
        fd = os.open(config, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            f = os.fstat(fd)
            if (not stat.S_ISREG(f.st_mode) or f.st_uid != os.geteuid() or
                    stat.S_IMODE(f.st_mode) != 0o600 or f.st_nlink != 1 or
                    f.st_size < 0 or f.st_size > _CONFIG_MAX):
                raise PermissionError("denied")
            raw = os.read(fd, f.st_size + 1)
            if len(raw) != f.st_size:
                raise PermissionError("denied")
            c = os.lstat(config)
            if (c.st_dev, c.st_ino, c.st_mode, c.st_uid, c.st_nlink, c.st_size,
                    c.st_mtime_ns, c.st_ctime_ns) != (f.st_dev, f.st_ino, f.st_mode,
                    f.st_uid, f.st_nlink, f.st_size, f.st_mtime_ns, f.st_ctime_ns):
                raise PermissionError("denied")
            b = os.lstat(base)
            if (b.st_dev, b.st_ino, b.st_mode, b.st_uid, b.st_gid) != (
                    st.st_dev, st.st_ino, st.st_mode, st.st_uid, st.st_gid):
                raise PermissionError("denied")
        finally:
            os.close(fd)
        return raw, hashlib.sha256(raw).hexdigest()
    except (OSError, AttributeError):
        raise PermissionError("denied") from None


def _load_config():
    try:
        raw, digest = _read_config_raw()
        text = raw.decode("utf-8")
        config = json.loads(
            text,
            object_pairs_hook=_pairs_no_dup,
            parse_constant=_reject_constant,
        )
        _json_bounds(config, 0, [0])
        _validate_config(config)
        return config, digest
    except PermissionError:
        raise
    except Exception:
        raise PermissionError("denied")


def _require(condition):
    if not condition:
        raise ValueError("invalid config")


def _validate_grant(grant, route):
    _require(isinstance(grant, dict))
    scope = grant.get("scope")
    if scope == "high":
        keys = {
            "scope", "purpose", "project", "actor",
            "reference", "digest", "expires",
        }
        _require(set(grant.keys()) == keys)
        _require(_token_ok(grant["purpose"]))
        _require(grant["project"] == route["project"])
        _require(grant["actor"] == route["actor"])
        _require(_id_ok(grant["reference"]))
        _require(_digest_ok(grant["digest"]))
        _require(_positive_num(grant["expires"]))
    elif scope == "low":
        keys = {"scope", "purpose", "object", "actor", "expires"}
        _require(set(grant.keys()) == keys)
        _require(_token_ok(grant["purpose"]))
        _require(_id_ok(grant["object"]))
        _require(grant["actor"] == route["actor"])
        _require(_positive_num(grant["expires"]))
    else:
        raise ValueError("invalid grant")


def _validate_alerts_evidence(evidence):
    _require(isinstance(evidence, dict))
    _require(len(evidence) <= _MAX_EVIDENCE)
    keys = {"before", "after", "visibility", "contract_version"}
    for oid, item in evidence.items():
        _require(_id_ok(oid))
        _require(isinstance(item, dict) and set(item.keys()) == keys)
        _require(isinstance(item["before"], str))
        _require(isinstance(item["after"], str))
        _require(isinstance(item["visibility"], str))
        _require(_ascii_text(item["visibility"]))
        _require(_id_ok(item["contract_version"]))
        _b64decode(item["before"])
        _b64decode(item["after"])


def _validate_effect_evidence(item, route):
    _require(isinstance(item, dict))
    _require(set(item.keys()) <= {"kind", "fact_id", "sample", "withdrawn"})
    _require("kind" in item and "fact_id" in item)
    _require(item["kind"] in ("accepted", "corrected"))
    _require(_id_ok(item["fact_id"]))
    if "withdrawn" in item:
        withdrawn = item["withdrawn"]
        _require(isinstance(withdrawn, list) and len(withdrawn) == 0)
    if item["kind"] == "accepted":
        sample = item.get("sample")
        _require(isinstance(sample, list) and len(sample) == 4)
        _require(sample[0] == route["project"])
        _require(_id_ok(sample[1]))
        _require(type(sample[2]) is int and sample[2] > 0)
        _require(_id_ok(sample[3]))
    else:
        _require(item.get("sample") is None)


def _validate_version_evidence(ref, item):
    keys = {
        "version_id", "digest", "schema_ref", "author",
        "policy_ref", "epoch", "cutoff", "expires",
    }
    _require(isinstance(item, dict) and set(item.keys()) == keys)
    _require(item["version_id"] == ref and _id_ok(item["version_id"]))
    _require(_digest_ok(item["digest"]))
    _require(_id_ok(item["schema_ref"]))
    _require(_id_ok(item["author"]))
    _require(_id_ok(item["policy_ref"]))
    _require(_uint(item["epoch"]))
    _require(_num(item["cutoff"]))
    _require(_positive_num(item["expires"]))


def _validate_proposal_evidence(ref, item):
    keys = {
        "decision_id", "version_id", "version_digest", "decision_digest",
        "reviewer", "grantee", "expires_at", "control_ref",
        "predecessor_ref", "candidate_cost", "control_cost",
        "predecessor_cost", "preserved",
    }
    _require(isinstance(item, dict) and set(item.keys()) == keys)
    _require(item["decision_id"] == ref and _id_ok(item["decision_id"]))
    _require(_id_ok(item["version_id"]))
    _require(_digest_ok(item["version_digest"]))
    _require(_digest_ok(item["decision_digest"]))
    _require(_id_ok(item["reviewer"]))
    _require(_id_ok(item["grantee"]))
    _require(_positive_num(item["expires_at"]))
    _require(item["control_ref"] is None or _id_ok(item["control_ref"]))
    _require(
        item["predecessor_ref"] is None or _id_ok(item["predecessor_ref"])
    )
    _require(_num(item["candidate_cost"]))
    _require(_num(item["control_cost"]))
    _require(_num(item["predecessor_cost"]))
    _require(item["preserved"] is True)


def _validate_copy_evidence(ref, item):
    keys = {
        "decision_id", "version_id", "version_digest", "decision_digest",
        "reviewer", "grantee", "expires_at",
    }
    _require(isinstance(item, dict) and set(item.keys()) == keys)
    _require(item["decision_id"] == ref and _id_ok(item["decision_id"]))
    _require(_id_ok(item["version_id"]))
    _require(_digest_ok(item["version_digest"]))
    _require(_digest_ok(item["decision_digest"]))
    _require(_id_ok(item["reviewer"]))
    _require(_id_ok(item["grantee"]))
    _require(_positive_num(item["expires_at"]))


def _validate_generation_evidence(ref, item):
    keys = {"version_id", "generation", "version_digest", "decision_digest"}
    _require(isinstance(item, dict) and set(item.keys()) == keys)
    _require(item["version_id"] == ref and _id_ok(item["version_id"]))
    _require(_uint(item["generation"]))
    _require(_digest_ok(item["version_digest"]))
    _require(_digest_ok(item["decision_digest"]))


def _validate_observation(item):
    _require(isinstance(item, dict))
    _require(
        set(item) == {
            "version_id",
            "before",
            "after",
            "protected_before",
            "protected_after",
            "name",
            "category",
            "description",
            "visibility",
            "position",
        }
    )
    _require(_id_ok(item["version_id"]))
    for key in ("before", "after"):
        _require(isinstance(item[key], str))
        _require(
            4 <= len(item[key]) <= 87384
            and len(item[key]) % 4 == 0
        )
    _require(
        _digest_ok(item["protected_before"])
        and _digest_ok(item["protected_after"])
    )
    _require(_id_ok(item["name"]) and len(item["name"]) <= 31)
    _require(
        isinstance(item["category"], str)
        and item["category"] in ("basic", "advanced")
        and isinstance(item["visibility"], str)
        and item["visibility"] in ("public", "internal")
    )
    _require(
        _ascii_text(item["description"])
        and 1 <= len(item["description"]) <= 80
        and "|" not in item["description"]
    )
    _require(_uint(item["position"]) and item["position"] <= 255)


def _validate_memory_evidence(evidence, route):
    _require(isinstance(evidence, dict))
    allowed = {"effect", "version", "proposal", "copy", "generation", "observe"}
    _require(set(evidence.keys()) <= allowed)
    for kind, entries in evidence.items():
        _require(isinstance(entries, dict))
        _require(len(entries) <= _MAX_EVIDENCE)
        for ref, item in entries.items():
            _require(_id_ok(ref))
            _require(isinstance(item, dict))
            if kind == "effect":
                _validate_effect_evidence(item, route)
            elif kind == "version":
                _validate_version_evidence(ref, item)
            elif kind == "proposal":
                _validate_proposal_evidence(ref, item)
            elif kind == "copy":
                _validate_copy_evidence(ref, item)
            elif kind == "generation":
                _validate_generation_evidence(ref, item)
            elif kind == "observe":
                _validate_observation(item)


def _validate_route(route):
    _require(isinstance(route, dict))
    base = {
        "cwd", "dev", "ino", "actor", "project",
        "components", "capture", "grants",
    }
    conditional = {
        "alerts_root", "alerts_evidence",
        "versions", "memory_evidence",
    }
    keys = set(route.keys())
    _require(base <= keys)
    _require(keys <= base | conditional)

    _require(_valid_abs_path(route["cwd"]))
    _require(_uint(route["dev"]) and _uint(route["ino"]))
    _require(_id_ok(route["actor"]) and _id_ok(route["project"]))
    _require(_valid_abs_path(route["capture"]))

    components = route["components"]
    _require(isinstance(components, list))
    _require(1 <= len(components) <= 2)
    _require(len(components) == len(set(components)))
    _require(all(c in ("alerts", "memory") for c in components))

    if "alerts" in components:
        _require("alerts_root" in route and "alerts_evidence" in route)
        _require(_valid_abs_path(route["alerts_root"]))
        _validate_alerts_evidence(route["alerts_evidence"])
    else:
        _require("alerts_root" not in route and "alerts_evidence" not in route)

    if "memory" in components:
        _require("versions" in route and "memory_evidence" in route)
        _require(_valid_abs_path(route["versions"]))
        _validate_memory_evidence(route["memory_evidence"], route)
    else:
        _require("versions" not in route and "memory_evidence" not in route)

    grants = route["grants"]
    _require(isinstance(grants, list) and len(grants) <= _MAX_GRANTS)
    seen = set()
    for grant in grants:
        _validate_grant(grant, route)
        if grant["scope"] == "high":
            key = (
                "high", grant["purpose"], grant["project"],
                grant["actor"], grant["reference"],
                grant["digest"], grant["expires"],
            )
        else:
            key = (
                "low", grant["purpose"], grant["object"],
                grant["actor"], grant["expires"],
            )
        _require(key not in seen)
        seen.add(key)


def _route_storage(route):
    paths = [route["capture"]]
    if "alerts" in route["components"]:
        paths.append(route["alerts_root"])
    if "memory" in route["components"]:
        paths.append(route["versions"])
    return paths


def _validate_config(config):
    _require(isinstance(config, dict))
    _require(set(config.keys()) == {"version", "routes"})
    _require(type(config["version"]) is int and config["version"] == 1)
    routes = config["routes"]
    _require(isinstance(routes, list) and 1 <= len(routes) <= _MAX_ROUTES)
    seen = set()
    pinned = set()
    for route in routes:
        _validate_route(route)
        _require(route["cwd"] not in seen)
        seen.add(route["cwd"])
        pin = (route["dev"], route["ino"])
        _require(pin not in pinned)
        pinned.add(pin)
        _require(_check_pin(route))

    base, config_path = _config_paths()
    cache = {}
    _require(_ancestors_safe((base, config_path, _TRUSTED_ROOT), pinned, cache))
    trusted = cache.get(_TRUSTED_ROOT)
    _require(isinstance(trusted, tuple) and len(trusted) == 3 and trusted[2] is True)
    blocked = pinned | {trusted[:2]}
    owners = {}
    for route in routes:
        root = route["cwd"]
        if root != "/":
            _require(_ancestors_safe((os.path.dirname(root),), blocked, cache))
        storage_paths = _route_storage(route)
        _require(_ancestors_safe(storage_paths, pinned, cache))
        owner = route["cwd"]
        for storage in storage_paths:
            entry = cache[storage]
            if entry is False:
                key = ("path", storage)
            else:
                key = ("identity", entry[0], entry[1])
            _require(owners.setdefault(key, owner) == owner)


def _check_pin(route):
    try:
        st = os.lstat(route["cwd"])
    except OSError:
        return False
    return (
        stat.S_ISDIR(st.st_mode)
        and st.st_uid == os.geteuid()
        and st.st_dev == route["dev"]
        and st.st_ino == route["ino"]
    )


def _match_route(config, cwd, canonicalize=False):
    if not isinstance(cwd, str) or not cwd:
        return None
    if canonicalize:
        if not os.path.isabs(cwd) or _unsafe(cwd):
            return None
        try:
            cwd = os.path.realpath(cwd)
        except Exception:
            return None
    if not _valid_abs_path(cwd):
        return None
    for route in config["routes"]:
        if route["cwd"] == cwd:
            if not _check_pin(route):
                return None
            return route
    return None


def _verify_digest(expected):
    try:
        _raw, digest = _read_config_raw()
        return digest == expected
    except Exception:
        return False


def _require_unchanged(route, digest):
    if not _verify_digest(digest) or not _check_pin(route):
        raise PermissionError("denied")


def _ensure_trusted_outside(cwd):
    cache = {}
    if not _ancestors_safe((cwd, _TRUSTED_ROOT), set(), cache):
        raise PermissionError("denied")
    entries = (cache.get(cwd), cache.get(_TRUSTED_ROOT))
    if any(not isinstance(e, tuple) or len(e) != 3 or e[2] is not True
           for e in entries):
        raise PermissionError("denied")
    if not _ancestors_safe((_TRUSTED_ROOT,), {entries[0][:2]}, cache):
        raise PermissionError("denied")
    if not _ancestors_safe((cwd,), {entries[1][:2]}, cache):
        raise PermissionError("denied")


def _check_private_dir(path):
    if not _valid_abs_path(path):
        raise PermissionError("denied")
    try:
        st = os.lstat(path)
    except OSError:
        raise PermissionError("denied")
    if (stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode) or
            st.st_uid != os.geteuid() or
            (stat.S_IMODE(st.st_mode) & 0o077)):
        raise PermissionError("denied")


def _check_optional_private_dir(path):
    if not _valid_abs_path(path):
        raise PermissionError("denied")
    if os.path.lexists(path):
        _check_private_dir(path)


def _check_private_file(path, must_exist):
    if not _valid_abs_path(path):
        raise PermissionError("denied")
    parent = os.path.dirname(path)
    if parent == path:
        raise PermissionError("denied")
    _check_private_dir(parent)
    if os.path.lexists(path):
        try:
            st = os.lstat(path)
        except OSError:
            raise PermissionError("denied")
        if (stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode) or
                st.st_uid != os.geteuid() or
                (stat.S_IMODE(st.st_mode) & 0o077) or
                st.st_nlink != 1):
            raise PermissionError("denied")
    elif must_exist:
        raise PermissionError("denied")


def _make_high_auth(route, digest, read_until=None):
    def authorize(action, project, actor, reference, binding_digest):
        try:
            if not _token_ok(action):
                return False
            if project != route["project"] or actor != route["actor"]:
                return False
            if not _id_ok(reference) or not _digest_ok(binding_digest):
                return False
            if not _verify_digest(digest) or not _check_pin(route):
                return False
            track = read_until is not None and action in ("memory_status", "memory_list", "memory_observe")
            for grant in route["grants"]:
                if (grant["scope"] == "high" and
                        grant["purpose"] == action and
                        grant["project"] == project and
                        grant["actor"] == actor and
                        grant["reference"] == reference and
                        grant["digest"] == binding_digest and
                        grant["expires"] > time.time()):
                    if track:
                        deadline = grant["expires"]
                        def valid():
                            try:
                                return deadline > time.time() or _make_high_auth(route, digest)(
                                    action, project, actor, reference, binding_digest)
                            except Exception:
                                return False
                        read_until.append(valid)
                    return True
            return False
        except Exception:
            return False
    return authorize


def _make_low_auth(route, digest):
    def authorize(purpose, oid, actor, exp):
        try:
            if not _token_ok(purpose) or not _id_ok(oid):
                return False
            if actor != route["actor"] or not _num(exp) or exp < 0:
                return False
            if not _verify_digest(digest) or not _check_pin(route):
                return False
            now = time.time()
            for grant in route["grants"]:
                if (grant["scope"] == "low" and
                        grant["purpose"] == purpose and
                        grant["object"] == oid and
                        grant["actor"] == actor and
                        grant["expires"] > now and
                        exp <= grant["expires"]):
                    return True
            return False
        except Exception:
            return False
    return authorize


def _make_alert_resolve(route, digest):
    def resolve(oid):
        try:
            if not _id_ok(oid):
                return None
            if not _verify_digest(digest) or not _check_pin(route):
                return None
            evidence = route["alerts_evidence"].get(oid)
            if not isinstance(evidence, dict):
                return None
            before = _b64decode(evidence["before"])
            after = _b64decode(evidence["after"])
            return (
                before,
                after,
                evidence["visibility"],
                evidence["contract_version"],
            )
        except Exception:
            return None
    return resolve


def _freeze(value):
    if isinstance(value, dict):
        return MappingProxyType({
            key: _freeze(item) for key, item in value.items()
        })
    if isinstance(value, list):
        return tuple(_freeze(item) for item in value)
    return value


def _make_memory_resolve(route, digest):
    def resolve(kind, reference):
        try:
            if kind not in ("effect", "version", "proposal", "copy", "generation", "observe"):
                return None
            if not _id_ok(reference):
                return None
            if not _verify_digest(digest) or not _check_pin(route):
                return None
            entries = route["memory_evidence"].get(kind)
            if not isinstance(entries, dict):
                return None
            item = entries.get(reference)
            if not isinstance(item, dict):
                return None
            if kind == "effect":
                from tools.factory.product import Effect
                if item["kind"] == "accepted":
                    sample = item["sample"]
                    sample_tuple = (
                        sample[0], sample[1], sample[2], sample[3]
                    )
                else:
                    sample_tuple = None
                return Effect(
                    kind=item["kind"],
                    fact_id=item["fact_id"],
                    sample=sample_tuple,
                    withdrawn=(),
                )
            return _freeze(item)
        except Exception:
            return None
    return resolve


def _wrap_handler(inner, route, digest, alerts=False):
    def handler(args):
        _require_unchanged(route, digest)
        result = inner(args)
        words = args.split(None, 1)
        if alerts:
            if not words or words[0] in ("available", "list", "check"):
                _require_unchanged(route, digest)
        elif words and words[0] in ("status", "list", "observe"):
            _require_unchanged(route, digest)
        return result
    return handler


def _make_handler(route, digest, component, *, live=None, read_until=None):
    if component == "alerts":
        _check_private_file(route["capture"], True)
        _check_optional_private_dir(route["alerts_root"])
        from tools.learning.capture import Capture
        from tools.learning.notices import Notices

        low = _make_low_auth(route, digest)
        high = _make_high_auth(route, digest)
        resolve = _make_alert_resolve(route, digest)
        capture = Capture(route["capture"], route["project"], low)
        notices = Notices(
            route["alerts_root"],
            capture,
            route["actor"],
            high,
            resolve,
        )
        return _wrap_handler(notices.local_handler(route["grants"]), route, digest, True)

    if component == "memory":
        _check_private_file(route["capture"], True)
        _check_private_file(route["versions"], True)
        from tools.learning.capture import Capture
        from tools.learning.versions import Versions
        from tools.learning.memory import Memory

        low = _make_low_auth(route, digest)

        if live is not None:
            def wrap(auth):
                def authorize(*auth_args):
                    try:
                        if live() is not True:
                            return False
                        return auth(*auth_args)
                    except Exception:
                        return False
                return authorize
            low = wrap(low)

        resolve = _make_memory_resolve(route, digest)
        capture = Capture(route["capture"], route["project"], low)
        versions = Versions(route["versions"], route["project"], low)

        def handler(args):
            local_until = []
            high = _make_high_auth(route, digest, local_until)
            if live is not None:
                high = wrap(high)
            memory = Memory(
                versions,
                capture,
                route["actor"],
                high,
                resolve,
            )
            text = _wrap_handler(memory, route, digest)(args)
            words = args.split(None, 1)
            if words and words[0] in ("status", "list", "observe"):
                if text not in ("Denied.", "Unavailable."):
                    if len(local_until) != 1:
                        raise PermissionError("denied")
                    if live is not None:
                        try:
                            live_ok = live()
                        except Exception:
                            raise PermissionError("denied") from None
                        if live_ok is not True:
                            raise PermissionError("denied")
                    if words[0] == "observe":
                        row0 = memory._observed
                        grant_valid = local_until[0]

                        def valid():
                            try:
                                return (
                                    memory._read_version(row0[0]) == row0
                                    and row0[8] > int(time.time())
                                    and grant_valid()
                                )
                            except Exception:
                                return False
                    else:
                        valid = local_until[0]
                    if not valid():
                        raise PermissionError("denied")
                    if read_until is not None:
                        read_until.append(valid)
            return text
        return handler

    raise PermissionError("denied")


def _resolve_component(config, digest, component, cwd, *, live=None, read_until=None):
    if not _verify_digest(digest):
        raise PermissionError("denied")
    route = _match_route(config, cwd, False)
    if route is None or component not in route["components"]:
        raise PermissionError("denied")
    _ensure_trusted_outside(route["cwd"])
    return _make_handler(route, digest, component, live=live, read_until=read_until)


def _build_routes():
    try:
        config, digest = _load_config()
    except Exception:
        return {}
    components = set()
    for route in config["routes"]:
        components.update(route["components"])

    routes = {}

    def resolver_for(component):
        def resolver(cwd):
            return _resolve_component(config, digest, component, cwd)
        return resolver

    if "alerts" in components:
        routes["alerts"] = resolver_for("alerts")
    if "memory" in components:
        routes["memory"] = resolver_for("memory")
    return routes


def _admin_allowed(route, digest, exp):
    try:
        if not _num(exp):
            return False
        if not _verify_digest(digest) or not _check_pin(route):
            return False
        now = time.time()
        for grant in route["grants"]:
            if (grant["scope"] == "low" and
                    grant["purpose"] == "administer" and
                    grant["object"] == route["project"] and
                    grant["actor"] == route["actor"] and
                    grant["expires"] > now and
                    exp <= grant["expires"]):
                return True
        return False
    except Exception:
        return False


def _init_capture(cwd_arg):
    try:
        config, digest = _load_config()
        route = _match_route(config, cwd_arg, True)
        if route is None:
            return 2
        _ensure_trusted_outside(route["cwd"])
        path = route["capture"]
        if os.path.lexists(path):
            return 2
        _check_private_file(path, False)
        if not _admin_allowed(route, digest, time.time()):
            return 2

        from tools.learning.capture import Capture

        low = _make_low_auth(route, digest)
        capture = Capture(path, route["project"], low)
        capture.initialize()
        return 0
    except Exception:
        return 2


def _init_versions(cwd_arg, expiry_arg):
    try:
        if (not isinstance(expiry_arg, str) or not expiry_arg.isdigit()):
            return 2
        exp = int(expiry_arg)
        if exp <= int(time.time()):
            return 2
        config, digest = _load_config()
        route = _match_route(config, cwd_arg, True)
        if route is None or "memory" not in route["components"]:
            return 2
        _ensure_trusted_outside(route["cwd"])
        path = route["versions"]
        if os.path.lexists(path):
            return 2
        _check_private_file(path, False)
        if not _admin_allowed(route, digest, exp):
            return 2

        from tools.learning.versions import Versions

        low = _make_low_auth(route, digest)
        versions = Versions(path, route["project"], low)
        versions.initialize(route["actor"], exp)
        return 0
    except Exception:
        return 2


def main(argv=None):
    if argv is None:
        argv = sys.argv[1:]
    if argv and argv[0] == "terminal-v1":
        routes = _build_routes()
        return serve(argv, routes, sys.stdin.buffer, sys.stdout.buffer)
    if len(argv) == 2 and argv[0] == "init-capture":
        return _init_capture(argv[1])
    if len(argv) == 3 and argv[0] == "init-versions":
        return _init_versions(argv[1], argv[2])
    return 2


if __name__ == "__main__":
    sys.exit(main())
