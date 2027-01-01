"""Bounded v1 records for the coordinator and independent local components."""

import json
import re

MAX_LINE = 65536
MAX_EVENT = 4096
_MAX_INT = 2**53 - 1
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}")
_TOKENS = re.compile(rb'"(?:[^"\\]|\\.)*"|[]["{}:,]')


class ProtocolError(ValueError):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


def _require(condition, code="invalid"):
    if not condition:
        raise ProtocolError(code)


def _id(value):
    return type(value) is str and _ID.fullmatch(value) is not None


def _uint(value):
    return type(value) is int and 0 <= value <= _MAX_INT


def _positive(value):
    return _uint(value) and value > 0


def _ids(value):
    return (type(value) is list and len(value) <= 128 and all(map(_id, value))
            and len(set(value)) == len(value))


def _paths(value):
    if type(value) is not list or len(value) > 128:
        return False
    for path in value:
        if (type(path) is not str or len(path) > 512 or not path.isprintable()
                or "\\" in path or ":" in path or
                any(p in ("", ".", "..") for p in path.removesuffix("/").split("/"))):
            return False
    return len(set(value)) == len(value)


def _text(value):
    return (type(value) is str and len(value) <= 8192 and value.strip()
            and all(c.isprintable() or c in "\n\t" for c in value))


def _enum(names):
    options = names.split()
    return lambda value: value in options


def _object(required, optional="", **checks):
    fields = set(required.split())
    allowed = fields.union(optional.split())

    def matches(record):
        return (type(record) is dict and fields <= record.keys() <= allowed
                and all(checks.get(key, _id)(value) for key, value in record.items()))

    return matches


def _record(required, optional="", **checks):
    return _object("v project_id " + required, optional, v=_positive, **checks)


_EVENTS = {
    "job": {
        "job.accepted": "queued",
        "attempt.leased": "preflight running",
        "attempt.progress": "preflight running verifying",
        "operation.selected": "preflight running",
        "operation.abstained": "preflight running waiting_input",
        "candidate.ready": "verifying",
        "evidence.stale": "queued paused verifying",
        "decision.required": "waiting_input",
        "decision.recorded": "queued paused",
        "verification.finished": "reviewable failed indeterminate",
        "delivery.recorded": "reviewable delivered",
        "job.paused": "paused",
        "job.resumed": "queued",
        "job.retried": "queued",
        "job.closed": "delivered failed cancelled superseded",
    },
    "product": {f"product.{s}": s for s in ("reviewed", "corrected", "accepted", "reverted")},
    "learning": {f"learning.{s}": s for s in ("proposed", "approved", "revoked")},
    "operation": {
        "operation.selected": "selected",
        "operation.abstained": "abstained",
        "candidate.ready": "verifying",
        "evidence.stale": "suspended",
        "verification.finished": "reviewable failed indeterminate",
    },
}
_PURPOSE = _enum("observe persist warn propose edit_copy share publish review delegate answer infer administer purge")
_RESULT = _enum("pass fail indeterminate")
_ERRORS = _enum("invalid limit version scope stale gap conflict denied expired unsupported indeterminate")
_SCHEMAS = {
    "event": _record("event_id stream_kind stream_id seq actor type at state reason payload_ref",
                     "job_id job_revision attempt_id description_ref",
                     seq=_positive, at=_uint, job_revision=_positive),
    "project": _record("organization repository_ref installation_ref policy_ref regions permissions_ref "
                       "budget_microusd retention_seconds",
                       regions=_ids, budget_microusd=_uint, retention_seconds=_uint),
    "job": _record("job_id job_revision origin objective base scope policy_ref acceptance_ref "
                   "execution_profile depends_on limits", "memory_ref model_ref",
                   job_revision=_positive, objective=_text,
                   origin=_object("source object revision"),
                   base=_object("revision tree selection snapshot"),
                   scope=_object("read write publish", read=_paths, write=_paths,
                                 publish=_enum("none review pull_request")),
                   execution_profile=_enum("local_offline local_mediated remote_offline remote_mediated"),
                   depends_on=_ids, limits=_object("workers attempts seconds cost_microusd",
                       workers=_positive, attempts=_positive, seconds=_positive, cost_microusd=_uint)),
    "attempt": _record("attempt_id job_id job_revision phase epoch generation owner expires_at "
                       "executor_ref workspace_ref assumptions_ref reservation_ref",
                       "candidate_id parent_id usage_ref exit_reason",
                       job_revision=_positive, phase=_enum("preflight running verifying"),
                       epoch=_positive, generation=_positive, expires_at=_positive),
    "candidate": _record("candidate_id origin_ref selection snapshot tree diff_ref artifacts "
                         "dependencies_ref assumptions_ref", "operation_ref job_id job_revision attempt_id",
                         artifacts=_ids, job_revision=_positive),
    "verdict": _record("candidate_id revision scenario_ref environment_ref product preservation "
                       "infrastructure usage_ref evidence_ref", revision=_positive,
                       product=_RESULT, preservation=_RESULT, infrastructure=_RESULT),
    "decision": _record("decision_id actor policy_ref purpose object_id revision destination action "
                        "reason issued_at expires_at", "base_tree candidate_tree",
                        purpose=_PURPOSE, revision=_positive, action=_enum("approve deny revoke"),
                        issued_at=_uint, expires_at=_positive),
    "delivery": _record("delivery_id candidate_id tree diff_ref destination state",
                        "remote_ref reconciled_at", reconciled_at=_uint,
                        state=_enum("pending uncertain recorded failed")),
    "product_change": _record("change_id revision origin_ref base_tree final_tree fragment actor evidence_ref "
                              "permission_ref", "previous_ref candidate_id job_id job_revision commit_ref pr_ref",
                              revision=_positive, job_revision=_positive),
    "operation": _record("operation_id revision contract_ref dependencies_ref examples_ref metrics_ref "
                         "provenance_ref authorization_ref state", "previous_revision",
                         revision=_positive, previous_revision=_positive,
                         state=_enum("proposed shadow authorized suspended revoked retired")),
    "error": _record("code", "current_revision cursor", code=_ERRORS, current_revision=_uint, cursor=_uint),
}

_COMMANDS = {
    "create": "objective origin_ref selection",
    "get": "",
    "follow": "cursor",
    "pause": "",
    "answer": "question_id choice",
    "resume": "",
    "cancel": "",
    "retry": "",
    "approve_publication": "base_tree candidate_tree destination",
    "revoke": "decision_id",
}
for _name, _fields in _COMMANDS.items():
    _common = "action actor object_id "
    if _name not in ("get", "follow"):
        _common += "idempotency_key expected_revision "
    _SCHEMAS["control/" + _name] = _record(_common + _fields, expected_revision=_uint,
                                          cursor=_uint, objective=_text)


def validate(record, kind="event"):
    """Validate a materialized object. Use decode at untrusted byte boundaries."""
    _require(type(record) is dict and _positive(record.get("v")))
    _require(record["v"] == 1, "version")
    if kind == "control":
        _require(_id(record.get("action")))
        kind += "/" + record["action"]
    else:
        _require(type(kind) is str and not kind.startswith("control/"))
    _require(kind in _SCHEMAS, "unsupported")
    _require(_SCHEMAS[kind](record))
    if kind in ("event", "candidate", "product_change"):
        _require(("job_id" in record) == ("job_revision" in record))
        _require("attempt_id" not in record or "job_id" in record)
    if kind == "event":
        states = _EVENTS.get(record["stream_kind"], {}).get(record["type"], "")
        _require(record["state"] in states.split())
        if record["stream_kind"] == "job":
            _require(record["stream_id"] == record.get("job_id"))
        if record["type"].startswith("attempt."):
            _require("attempt_id" in record)
    elif kind == "job":
        _require(record["job_id"] not in record["depends_on"])
        if record["execution_profile"].endswith("_mediated"):
            _require("model_ref" in record)
    elif kind == "decision":
        _require(record["issued_at"] < record["expires_at"])
        trees = record["purpose"] == "publish"
        _require(("base_tree" in record) == trees and ("candidate_tree" in record) == trees)
    elif kind == "operation":
        _require(record.get("previous_revision", 0) < record["revision"])
    elif kind.startswith("control/") and "expected_revision" in record:
        _require((record["expected_revision"] == 0) == (record["action"] == "create"))
    return record


def _unique(pairs):
    obj = dict(pairs)
    _require(len(obj) == len(pairs))
    return obj


def _integer(token):
    _require(len(token) <= 16 and token[0] != "-")
    value = int(token)
    _require(_uint(value))
    return value


def _reject(token):
    raise ProtocolError("invalid")


def _bound_containers(line):
    depth = separators = 0
    for match in _TOKENS.finditer(line):
        token = line[match.start()]
        if token == ord('"'):
            _require(match.end() - match.start() > 1)
        elif token in b"[{":
            depth += 1
            _require(depth <= 8, "limit")
        elif token in b"]}":
            depth -= 1
            _require(depth >= 0)
        elif token in b":,":
            separators += 1
            _require(separators <= 512, "limit")


def decode(line, kind="event"):
    """Decode one complete LF-terminated UTF-8 frame, including the terminator."""
    _require(type(line) is bytes)
    _require(len(line) <= (MAX_EVENT if kind == "event" else MAX_LINE), "limit")
    _require(line.endswith(b"\n") and line.count(b"\n") == 1 and b"\r" not in line)
    if kind == "event":
        # Flat event IDs cannot contain commas, brackets or braces.
        _require(line.count(b"{") == 1 and b"[" not in line and line.count(b",") < 16)
    else:
        _bound_containers(line)
    try:
        record = json.loads(line.decode("utf-8"), object_pairs_hook=_unique,
                            parse_int=_integer, parse_float=_reject, parse_constant=_reject)
    except (UnicodeError, json.JSONDecodeError):
        raise ProtocolError("invalid") from None
    return validate(record, kind)


class Cursor:
    """One stream per cursor. Restore with the last confirmed event from a trusted snapshot."""

    def __init__(self, project_id, stream_kind, stream_id, last=None):
        _require(_id(project_id) and _id(stream_id) and _id(stream_kind) and stream_kind in _EVENTS)
        self._scope = project_id, stream_kind, stream_id
        self._last = None
        if last is not None:
            self._check_scope(validate(last))
            self._last = last.copy()

    def _check_scope(self, event):
        _require(self._scope == (event["project_id"], event["stream_kind"], event["stream_id"]), "scope")

    def accept(self, line):
        return self._advance(decode(line))

    # Canonical event fits 4096 bytes: fixed schema, at most 16 fields,
    # ASCII IDs max 128 or uint53, no escaping.
    @staticmethod
    def _snapshot_event(event):
        _require(type(event) is dict and len(event) <= 16
                 and all(type(key) is str for key in event))
        return event.copy()

    def accept_event(self, event):
        return self._advance(validate(self._snapshot_event(event)))

    def _advance(self, event):
        self._check_scope(event)
        last = self._last
        if last:
            if event == last:
                return None
            _require(event["seq"] >= last["seq"], "stale")
            _require(event["seq"] != last["seq"] and event["event_id"] != last["event_id"], "conflict")
        _require(event["seq"] == (last["seq"] if last else 0) + 1, "gap")
        if event["stream_kind"] == "job":
            new = event["type"] == "job.accepted"
            _require(new or (last and last["type"] != "job.closed"), "stale")
            _require(event["job_revision"] == (last["job_revision"] if last else 0) + int(new), "stale")
        self._last = event.copy()
        return event
