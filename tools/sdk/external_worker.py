"""Optional external worker for standard process fallback.

Input: exactly one LF-terminated UTF-8 JSON object on stdin.
  execute: {"v":1,"external_owner":ID,"project":ID,"job":ID,"revision":N,
            "correlation":ID,"action":"execute","reference":ID}
  cancel:  same object without "reference".
Output: exactly one bounded LF-terminated JSON object on stdout:
  {"v":1,"status":STATUS,"digest":HEX64}  only when STATUS is "ok".
  STATUS is one of ok, cancelled, denied, invalid, conflict, failed.

Host contract, supplied by the queue owner as an object with these methods:
  authorize(identity) -> True only for a live exact immutable identity.
  claim(identity) -> non-None opaque token, atomically claiming the identity.
  cancel(identity) -> True only if cancellation is recorded atomically.
  resolve(identity) -> Edit for the approved reference only.
  verify(identity, digest, result) -> True only if the host verifier accepts it.
  publish_if_live(token, identity, digest, result) -> True only if the token is
    still live and publication happened atomically. It must not publish after
    cancellation.

The host must make authorize, claim, cancel, and publish_if_live race-safe and
must not replay an identity. Raw result bytes go only to in-process host
callbacks and are never written to stdout. Direct file execution has no host
and returns denied. A process fallback launches a bootstrap that imports this
module and calls main(host).
"""

import hashlib
import json
import re
import sys
from dataclasses import dataclass
from typing import Optional, Tuple, Any

from tools.factory.isolation import edit_range

MAX_IN = 65536
MAX_OUT = 512
MAX_INT = 2 ** 53 - 1
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}")


class ProtocolError(ValueError):
    pass


@dataclass(frozen=True)
class Identity:
    external_owner: str
    project: str
    job: str
    revision: int
    correlation: str
    action: str
    reference: str = ""


@dataclass(frozen=True)
class Edit:
    data: bytes
    sha256: str
    offset: int
    expected: bytes
    replacement: bytes
    max_bytes: int


def _unique(pairs):
    obj = {}
    for key, value in pairs:
        if type(key) is not str or not key.isprintable() or key in obj:
            raise ProtocolError("invalid")
        obj[key] = value
    return obj


def _integer(token):
    if len(token) > 16 or token[0] == "-":
        raise ProtocolError("invalid")
    value = int(token)
    if not 0 <= value <= MAX_INT:
        raise ProtocolError("invalid")
    return value


def _reject(token):
    raise ProtocolError("invalid")


_BAD_BYTES = re.compile(rb"[\x00-\x1f\x7f]")
_DECODER = json.JSONDecoder(
    object_pairs_hook=_unique,
    parse_int=_integer,
    parse_float=_reject,
    parse_constant=_reject,
)


def _id(value):
    return type(value) is str and _ID.fullmatch(value) is not None


def _valid(record):
    if type(record) is not dict:
        return False
    for key in record:
        if type(key) is not str:
            return False
    action = record.get("action")
    if type(action) is not str:
        return False
    if action == "execute":
        if len(record) != 8:
            return False
    elif action == "cancel":
        if len(record) != 7:
            return False
    else:
        return False
    v = record.get("v")
    if type(v) is not int or v != 1:
        return False
    if not _id(record.get("external_owner")):
        return False
    if not _id(record.get("project")):
        return False
    if not _id(record.get("job")):
        return False
    if not _id(record.get("correlation")):
        return False
    revision = record.get("revision")
    if type(revision) is not int or not 0 < revision <= MAX_INT:
        return False
    if action == "execute" and not _id(record.get("reference")):
        return False
    return True


def _decode(line):
    if type(line) is not bytes or len(line) > MAX_IN or not line.endswith(b"\n"):
        raise ProtocolError("invalid")
    if _BAD_BYTES.search(line, 0, len(line) - 1) is not None:
        raise ProtocolError("invalid")
    try:
        record = _DECODER.decode(line.decode("utf-8"))
    except (UnicodeError, json.JSONDecodeError, RecursionError):
        raise ProtocolError("invalid") from None
    if not _valid(record):
        raise ProtocolError("invalid")
    return record


def _identity(record):
    return Identity(
        record["external_owner"],
        record["project"],
        record["job"],
        record["revision"],
        record["correlation"],
        record["action"],
        record.get("reference", ""),
    )


def _abandon(host, identity):
    try:
        host.cancel(identity)
    except Exception:
        pass


def _require_live(host, identity):
    if host.authorize(identity) is not True:
        raise ValueError("policy_revoked")


def _execute(host, identity):
    try:
        if host.authorize(identity) is not True:
            return "denied", None
    except Exception:
        return "denied", None
    try:
        token = host.claim(identity)
    except Exception:
        return "failed", None
    if token is None:
        return "conflict", None
    try:
        _require_live(host, identity)
        edit = host.resolve(identity)
        _require_live(host, identity)
        if type(edit) is not Edit:
            raise ValueError("invalid_edit")
        result = edit_range(
            edit.data,
            sha256=edit.sha256,
            offset=edit.offset,
            expected=edit.expected,
            replacement=edit.replacement,
            max_bytes=edit.max_bytes,
        )
        digest = hashlib.sha256(result).hexdigest()
        _require_live(host, identity)
        if host.verify(identity, digest, result) is not True:
            raise ValueError("verification_failed")
        _require_live(host, identity)
        if host.publish_if_live(token, identity, digest, result) is not True:
            raise ValueError("publish_rejected")
        return "ok", digest
    except Exception:
        _abandon(host, identity)
        return "failed", None


def _cancel(host, identity):
    try:
        if host.authorize(identity) is not True:
            return "denied", None
        if host.cancel(identity) is True:
            return "cancelled", None
        return "conflict", None
    except Exception:
        return "failed", None


def run(record, host):
    if type(record) is not dict or len(record) not in (7, 8):
        return "invalid", None
    record = record.copy()
    if not _valid(record):
        return "invalid", None
    if host is None:
        return "denied", None
    return _run_validated(record, host)


def _run_validated(record, host):
    identity = _identity(record)
    if record["action"] == "cancel":
        return _cancel(host, identity)
    return _execute(host, identity)


def _emit(stream, status, digest=None):
    record = {"v": 1, "status": status}
    if digest is not None:
        record["digest"] = digest
    raw = json.dumps(record, separators=(",", ":"), ensure_ascii=True).encode("ascii") + b"\n"
    if len(raw) > MAX_OUT:
        raise ProtocolError("output_limit")
    stream.write(raw)
    stream.flush()


def main(host, stdin=None, stdout=None):
    stdin = sys.stdin.buffer if stdin is None else stdin
    stdout = sys.stdout.buffer if stdout is None else stdout
    try:
        line = stdin.readline(MAX_IN + 1)
        record = _decode(line)
    except Exception:
        _emit(stdout, "invalid")
        return 1
    if host is None:
        _emit(stdout, "denied")
        return 1
    try:
        status, digest = _run_validated(record, host)
    except Exception:
        status, digest = "failed", None
    _emit(stdout, status, digest)
    return 0 if status in ("ok", "cancelled") else 1


if __name__ == "__main__":
    raise SystemExit(main(None))
