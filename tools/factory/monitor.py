"""Optional Python 3.9 factory monitor component.

Host contract:
- api.request(credential, tenant, project, wire) is the actual TeamAPI.request
  method. `wire` is one LF-terminated protocol v1 control frame in bytes.
- credential is opaque. It is passed only to api.request and never displayed.
- tenant, project, and actor are valid protocol IDs. project and actor scope
  every operation.
- resolve(ref) is called only with a valid protocol ID. It returns a dict that
  is a complete protocol v1 control/create record already validated by the
  host. Monitor validates it with protocol.validate(record, "control"), requires
  action == "create", project_id == project, actor == actor, selection == ref,
  and idempotency_key != ref. The returned mapping is not mutated. The record's
  own idempotency_key is sent on the wire.
- queue(project, actor, cursor, limit) returns {"jobs": [...], "cursor": int}.
  limit is 6. The returned cursor is a protocol uint and at least the
  requested cursor. It advances at least one per displayed distinct job, gaps
  allowed, and does not advance on an empty page. Each job mapping has job_id
  (protocol ID), job_revision (positive int), optional state (safe job state),
  and optional cost_microusd (protocol uint). Other keys are ignored. Recorded
  cost is informational and never a final bill. This is the authorized queue
  snapshot.
- __call__(args: str) -> str accepts only:
  delegate REF
  queue CURSOR
  follow ID CURSOR
  answer ID REV QUESTION CHOICE KEY
  cancel ID REV KEY
- Optional diff(approval, index, offset, artifact) returns bounded printable
  ASCII display text for diff APPROVAL or diff APPROVAL INDEX OFFSET HASH.
  If omitted, diff is unsupported.
- Returned text is bounded ASCII display text. Mutations return only a pending
  receipt. follow returns the API cursor when all returned events fit. On
  overflow it returns the last displayed seq so no undisplayed event is
  skipped. A decision.required event may show a historical attempt_id and
  revision for answer. Answer validation still needs live authority.
- No network, shell, database, or credential output is used.
"""

import json

from . import protocol

_MAX_TEXT = 3500
_FOLLOW_BUDGET = 2500
_MAX_ARGS = 1024
_PAGE_LIMIT = 6
_MAX_CURSOR_TOKEN = 16
_DIFF_INDEX_MAX = 255
_DIFF_OFFSET_MAX = 1048575
_DIFF_TEXT_MAX = 3000
_DIFF_HASH_LEN = 64

_JOB_STATES = frozenset((
    "queued", "preflight", "running", "verifying", "waiting_input",
    "paused", "reviewable", "failed", "indeterminate", "delivered",
    "cancelled", "superseded", "closed",
))

_ERROR_TEXT = {
    "invalid": "Invalid request.",
    "limit": "Request too large.",
    "version": "Unsupported version.",
    "scope": "Out of scope.",
    "stale": "Stale revision.",
    "gap": "Event gap.",
    "conflict": "Conflict.",
    "denied": "Denied.",
    "expired": "Expired.",
    "unsupported": "Unsupported.",
    "indeterminate": "Indeterminate.",
}


def _invalid():
    raise protocol.ProtocolError("invalid")


def _display(text):
    out = "".join(ch if 32 <= ord(ch) < 127 else " " for ch in text)
    if len(out) > _MAX_TEXT:
        out = out[:_MAX_TEXT - 3] + "..."
    out = out.strip()
    return out or "No result."


def _error_text(exc):
    if exc.__class__.__name__ == "Denied":
        return "Denied."
    code = getattr(exc, "code", None)
    if type(code) is str:
        return _ERROR_TEXT.get(code, "Request rejected.")
    return "Unavailable."


def _parse_uint(token):
    if (type(token) is not str or not token or len(token) > _MAX_CURSOR_TOKEN
            or not token.isascii() or not token.isdigit()):
        _invalid()
    value = int(token)
    if not protocol._uint(value):
        _invalid()
    return value


def _parse_rev(token):
    value = _parse_uint(token)
    if not protocol._positive(value):
        _invalid()
    return value


def _parse_bounded(token, maximum):
    value = _parse_uint(token)
    if (len(token) > 1 and token[0] == "0") or value > maximum:
        _invalid()
    return value


def _wire(record):
    protocol.validate(record, "control")
    line = json.dumps(record, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False) + "\n"
    return line.encode("utf-8")


class Monitor:
    def __init__(self, api, credential, tenant, project, actor, resolve, queue,
                 *, diff=None):
        if (not callable(getattr(api, "request", None))
                or not callable(resolve) or not callable(queue)
                or (diff is not None and not callable(diff))):
            raise ValueError("callbacks required")
        if not (protocol._id(tenant) and protocol._id(project)
                and protocol._id(actor)):
            raise ValueError("invalid scope")
        self.api = api
        self.credential = credential
        self.tenant = tenant
        self.project = project
        self.actor = actor
        self.resolve = resolve
        self.queue = queue
        self.diff = diff

    def __call__(self, args):
        try:
            if type(args) is not str or len(args) > _MAX_ARGS:
                return _display("Invalid command.")
            parts = args.strip().split()
            if not parts:
                return _display("Invalid command.")
            command = parts[0]
            if command == "delegate":
                return _display(self._delegate(parts))
            if command == "queue":
                return _display(self._queue(parts))
            if command == "follow":
                return _display(self._follow(parts))
            if command == "answer":
                return _display(self._answer(parts))
            if command == "cancel":
                return _display(self._cancel(parts))
            if command == "diff":
                if self.diff is None:
                    return _display("Unsupported command.")
                return _display(self._diff(parts))
            return _display("Unsupported command.")
        except Exception as exc:
            return _display(_error_text(exc))

    def _submit(self, record):
        receipt = self.api.request(
            self.credential, self.tenant, self.project, _wire(record)
        )
        if not protocol._id(receipt):
            _invalid()
        return receipt

    def _delegate(self, parts):
        if len(parts) != 2:
            _invalid()
        ref = parts[1]
        if not protocol._id(ref):
            _invalid()
        record = self.resolve(ref)
        if type(record) is not dict or record.get("action") != "create":
            _invalid()
        protocol.validate(record, "control")
        if (record["project_id"] != self.project
                or record["actor"] != self.actor
                or record["selection"] != ref
                or record["idempotency_key"] == ref):
            _invalid()
        receipt = self._submit(record)
        return "Pending receipt " + receipt + "."

    def _queue(self, parts):
        if len(parts) != 2:
            _invalid()
        cursor = _parse_uint(parts[1])
        page = self.queue(
            self.project, self.actor, cursor, _PAGE_LIMIT
        )
        if type(page) is not dict:
            _invalid()
        jobs = page.get("jobs")
        next_cursor = page.get("cursor")
        if type(jobs) is not list or len(jobs) > _PAGE_LIMIT:
            _invalid()
        if not protocol._uint(next_cursor) or next_cursor < cursor:
            _invalid()
        if not jobs:
            if next_cursor != cursor:
                _invalid()
        elif next_cursor < cursor + len(jobs):
            _invalid()
        entries = []
        seen = set()
        for job in jobs:
            if type(job) is not dict:
                _invalid()
            job_id = job.get("job_id")
            revision = job.get("job_revision")
            if not protocol._id(job_id) or not protocol._positive(revision):
                _invalid()
            if job_id in seen:
                _invalid()
            seen.add(job_id)
            entry = job_id + " r" + str(revision)
            state = job.get("state")
            if state is not None:
                if type(state) is not str or state not in _JOB_STATES:
                    _invalid()
                entry += " " + state
            if "cost_microusd" in job:
                cost = job["cost_microusd"]
                if not protocol._uint(cost):
                    _invalid()
                entry += " recorded cost " + str(cost) + " microusd"
            entries.append(entry)
        if entries:
            return ("Queue " + "; ".join(entries)
                    + "; next cursor " + str(next_cursor) + ".")
        return "Queue empty; next cursor " + str(next_cursor) + "."

    def _follow(self, parts):
        if len(parts) != 3:
            _invalid()
        job_id = parts[1]
        if not protocol._id(job_id):
            _invalid()
        cursor = _parse_uint(parts[2])
        record = {
            "v": 1,
            "project_id": self.project,
            "action": "follow",
            "actor": self.actor,
            "object_id": job_id,
            "cursor": cursor,
        }
        result = self.api.request(
            self.credential, self.tenant, self.project, _wire(record)
        )
        if type(result) is not dict:
            _invalid()
        events = result.get("events")
        next_cursor = result.get("cursor")
        if type(events) is not list or not protocol._uint(next_cursor):
            _invalid()
        if next_cursor < cursor:
            _invalid()
        validated = []
        expected = cursor + 1
        for event in events:
            ev = protocol.validate(event, "event")
            if (ev["project_id"] != self.project
                    or ev["stream_kind"] != "job"
                    or ev["stream_id"] != job_id
                    or ev.get("job_id") != job_id):
                _invalid()
            if ev["seq"] != expected:
                raise protocol.ProtocolError("gap")
            validated.append(ev)
            expected += 1
        if validated and next_cursor != validated[-1]["seq"]:
            _invalid()
        if not validated:
            if next_cursor != cursor:
                _invalid()
            return "No new events; cursor " + str(next_cursor) + "."
        entries = []
        used = 0
        last = cursor
        overflow = False
        for ev in validated:
            entry = "#" + str(ev["seq"]) + " " + ev["type"] + " " + ev["state"]
            if ev["type"] == "decision.required" and "attempt_id" in ev:
                entry += " question " + ev["attempt_id"] + " r" + str(ev["job_revision"])
            extra = len(entry) + (2 if entries else 0)
            if used + extra > _FOLLOW_BUDGET:
                overflow = True
                break
            entries.append(entry)
            used += extra
            last = ev["seq"]
        if overflow:
            body = "; ".join(entries) if entries else "Overflow"
            return ("Status " + body + "; more events; cursor "
                    + str(last if entries else cursor) + ".")
        return "Status " + "; ".join(entries) + "; cursor " + str(next_cursor) + "."

    def _answer(self, parts):
        if len(parts) != 6:
            _invalid()
        job_id, rev_token, question, choice, key = parts[1:6]
        if (not protocol._id(job_id) or not protocol._id(question)
                or not protocol._id(choice) or not protocol._id(key)):
            _invalid()
        revision = _parse_rev(rev_token)
        record = {
            "v": 1,
            "project_id": self.project,
            "action": "answer",
            "actor": self.actor,
            "object_id": job_id,
            "idempotency_key": key,
            "expected_revision": revision,
            "question_id": question,
            "choice": choice,
        }
        receipt = self._submit(record)
        return "Pending receipt " + receipt + "."

    def _cancel(self, parts):
        if len(parts) != 4:
            _invalid()
        job_id, rev_token, key = parts[1:4]
        if not protocol._id(job_id) or not protocol._id(key):
            _invalid()
        revision = _parse_rev(rev_token)
        record = {
            "v": 1,
            "project_id": self.project,
            "action": "cancel",
            "actor": self.actor,
            "object_id": job_id,
            "idempotency_key": key,
            "expected_revision": revision,
        }
        receipt = self._submit(record)
        return "Pending receipt " + receipt + "."

    def _diff(self, parts):
        if len(parts) not in (2, 5) or not protocol._id(parts[1]):
            _invalid()
        approval = parts[1]
        if len(parts) == 2:
            index, offset, artifact = 0, 0, None
        else:
            index = _parse_bounded(parts[2], _DIFF_INDEX_MAX)
            offset = _parse_bounded(parts[3], _DIFF_OFFSET_MAX)
            artifact = parts[4]
            if (len(artifact) != _DIFF_HASH_LEN
                    or any(ch not in "0123456789abcdef" for ch in artifact)):
                _invalid()
        text = self.diff(approval, index, offset, artifact)
        if (type(text) is not str or not 1 <= len(text) <= _DIFF_TEXT_MAX
                or any(not (32 <= ord(ch) < 127) for ch in text)):
            _invalid()
        return text
