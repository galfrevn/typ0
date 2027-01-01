"""Optional MCP JSON-RPC adapter for the supplied remote contract.

Host supplied pieces:
- registry: RunnerRegistry
- grant: LeaseGrant
- transport(payload, timeout_ms=...) -> response dict. The host adds authentication.
- authorize(grant, files, revision, task) -> Deployment. The host verifies the
  exact immutable approved task and the signed live mapping.
- reserve_funds(grant, deployment) -> True. The host reserves worst-case funds.
- verify_patch(grant, deployment, files, patch) -> 64 hex digest. Never executes the patch.
- reconcile(grant, deployment, job_id_or_none, outcome) -> True. External reconciliation.

Limits and blockers:
- No network, credentials, filesystem access, polling, or patch execution.
- One adapter per lease. Public calls are serialized. Start is attempted at most once.
- The host transport must use the supplied remote MCP contract and authenticated headers.
- The remote contract does not bind a job to a lease or expose image/check/model/snapshot.
  The host authorization and reconciliation callbacks must close that gap.
- Observed request counts are validated only as a bound. They are never treated as cost.
- A finalized lease cannot receive a per-lease teardown proof in the supplied registry.
  Success finalizes the lease, so host reconciliation with outcome "done" must
  include independent teardown confirmation. Teardown proof is for
  non-finalized leases.
- The adapter does not claim physical teardown. Only the registry and host proof do.
- The raw task string is never logged or included in errors.

Host obligations:
- transport must send the exact supplied remote MCP contract with authenticated
  headers and must not substitute endpoints or credentials.
- authorize must verify the exact immutable approved task and the signed live
  mapping, and must reject stale or revoked leases.
- reserve_funds must reserve worst-case funds and must never refund unverified
  costs. The adapter never calls a refund.
- verify_patch must never execute the patch and must return a 64 hex digest.
- reconcile must never refund unverified costs. For outcome "done" it must
  include independent teardown confirmation, because a finalized lease cannot
  receive a per-lease teardown proof.
- cancel is authorized solely by the preexisting exact immutable cleanup
  requirement. The adapter does not revalidate before cancel and allows a
  compensating cancel near or after the deadline.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
import re
import threading
import time
from typing import Any, Callable, Optional

from .runners import LeaseGrant, Rejected, RunnerRegistry

__all__ = (
    "Adapter",
    "Deployment",
    "Summary",
    "VerifiedResult",
    "AdapterError",
    "Blocked",
    "ProtocolError",
    "Uncertain",
    "RemoteError",
)

_MAX_REQUEST_BYTES = 16384
_MAX_TOOL_TEXT = 393216
_MAX_PATCH = 65536
_MAX_ERROR = 512
_MAX_FIELD = 512
_MAX_TASK_UTF16 = 4096
_MAX_REQUESTS = 20
_MAX_TIMEOUT_MS = 300000
_DEFAULT_TIMEOUT_MS = 30000
_MAX_SAFE_INT = (1 << 53) - 1

_HEX = frozenset("0123456789abcdef")
_UUID = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"
)
_STATUSES = frozenset(("queued", "running", "done", "cancelled", "failed"))


class AdapterError(ValueError):
    pass


class Blocked(AdapterError):
    pass


class ProtocolError(AdapterError):
    pass


class Uncertain(AdapterError):
    pass


class RemoteError(AdapterError):
    pass


@dataclass(frozen=True)
class Deployment:
    grant: LeaseGrant
    revision: str
    image: str
    check: str
    version: str
    model: str


@dataclass(frozen=True)
class Summary:
    id: str
    status: str
    revision: str
    requests: int
    exit_code: Optional[int]


@dataclass(frozen=True)
class VerifiedResult:
    job_id: str
    revision: str
    patch: str
    result_digest: str


def _is_int(value):
    return type(value) is int


def _is_hex64(value):
    return (
        type(value) is str
        and len(value) == 64
        and all(c in _HEX for c in value)
    )


def _validate_revision(value):
    if (
        type(value) is not str
        or len(value) != 40
        or any(c not in _HEX for c in value)
    ):
        raise Blocked("revision")


def _utf16_len(value):
    return sum(2 if ord(c) > 0xFFFF else 1 for c in value)


def _validate_task(value):
    if (
        type(value) is not str
        or len(value) > _MAX_TASK_UTF16
        or not value.strip()
        or "\0" in value
        or _utf16_len(value) > _MAX_TASK_UTF16
    ):
        raise Blocked("task")


def _validate_job_id(value):
    if type(value) is not str or not _UUID.fullmatch(value):
        raise ProtocolError("job id")


def _validate_deployment_text(value, name):
    if type(value) is not str or not 1 <= len(value) <= _MAX_FIELD:
        raise Blocked(name)
    if any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise Blocked(name)


def _reject_json_constant(value):
    raise ValueError("invalid json constant")


def _json_object(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj or type(value) in (dict, list):
            raise ValueError("json shape")
        obj[key] = value
    return obj


class Adapter:
    def __init__(
        self,
        registry,
        grant,
        transport,
        authorize,
        reserve_funds,
        verify_patch,
        reconcile,
        *,
        timeout_ms=_DEFAULT_TIMEOUT_MS,
    ):
        if type(registry) is not RunnerRegistry:
            raise Blocked("registry")
        if type(grant) is not LeaseGrant or not _is_hex64(grant.lease_id):
            raise Blocked("grant")
        for name, callback in (
            ("transport", transport),
            ("authorize", authorize),
            ("reserve_funds", reserve_funds),
            ("verify_patch", verify_patch),
            ("reconcile", reconcile),
        ):
            if not callable(callback):
                raise Blocked(name)
        if not _is_int(timeout_ms) or not 1 <= timeout_ms <= _MAX_TIMEOUT_MS:
            raise Blocked("timeout_ms")

        self._registry = registry
        self._grant = grant
        self._transport = transport
        self._authorize = authorize
        self._reserve_funds = reserve_funds
        self._verify_patch = verify_patch
        self._reconcile = reconcile
        self._timeout_ms = timeout_ms
        self._lock = threading.Lock()

        self._deployment = None
        self._files = None
        self._revision = None
        self._task = None
        self._job_id = None
        self._job_status = None
        self._start_attempted = False
        self._start_accepted = False
        self._finalized = False
        self._verified = None
        self._reconciled = set()
        self._next_id = 0

    def start(self, revision, task, files):
        with self._lock:
            return self._start(revision, task, files)

    def status(self):
        with self._lock:
            return self._status()

    def result(self):
        with self._lock:
            return self._result()

    def cancel(self):
        with self._lock:
            return self._cancel()

    def prove_teardown(self, proof):
        with self._lock:
            self._prove_teardown(proof)

    def _start(self, revision, task, files):
        if self._start_attempted:
            raise Blocked("start already attempted")
        if self._finalized:
            raise Blocked("lease finalized")
        _validate_revision(revision)
        _validate_task(task)
        if type(files) is not tuple:
            raise Blocked("files")
        if not self._request_fits("start", {"revision": revision, "task": task}):
            raise Blocked("request size")

        try:
            deployment = self._authorize(
                self._grant, files, revision, task
            )
            self._validate_deployment(deployment, revision)
            self._registry.confirm_bytes(self._grant, files)
            reserved = self._reserve_funds(self._grant, deployment)
            if reserved is not True:
                raise Blocked("funds reserve")
        except Exception:
            self._revoke_open()
            raise

        self._deployment = deployment
        self._files = files
        self._revision = revision
        self._task = task
        self._start_attempted = True

        try:
            self._revalidate()
            data = self._call_tool(
                "start", {"revision": revision, "task": task}
            )
            summary, _ = self._parse_summary(data, allow_patch=False)
            if summary.status != "queued" or summary.requests != 0:
                raise ProtocolError("start response")
            self._job_id = summary.id
            self._start_accepted = True
            self._require_live_lease()
        except Blocked:
            self._revoke_open()
            self._require_reconcile(self._job_id, "start_failed")
            raise
        except (Uncertain, ProtocolError, RemoteError) as exc:
            self._revoke_open()
            self._require_reconcile(self._job_id, "start_failed")
            if type(exc) is Uncertain or type(exc) is RemoteError:
                raise
            raise Uncertain("start response uncertain") from exc

        self._job_status = summary.status
        return summary

    def _status(self):
        if self._finalized:
            raise Blocked("lease finalized")
        if not self._start_accepted or self._job_id is None:
            raise Blocked("repair id unknown")

        job_id = self._job_id
        try:
            self._revalidate()
            data = self._call_tool("status", {"id": job_id})
            summary, _ = self._parse_summary(data, allow_patch=False)
            if summary.id != job_id:
                raise ProtocolError("job id")
            self._require_live_lease()
        except RemoteError as exc:
            self._revoke_open()
            self._require_reconcile(job_id, "status_rejected")
            raise
        except (Uncertain, ProtocolError, Blocked) as exc:
            self._revoke_open()
            self._require_reconcile(job_id, "status_failed")
            raise

        if summary.status in ("failed", "cancelled"):
            self._revoke_open()
            self._require_reconcile(job_id, summary.status)
        self._job_status = summary.status
        return summary

    def _result(self):
        if self._verified is not None:
            return self._verified
        if self._finalized:
            raise Blocked("lease finalized")
        if (
            not self._start_accepted
            or self._job_id is None
            or self._deployment is None
            or self._files is None
            or self._revision is None
        ):
            raise Blocked("repair id unknown")

        job_id = self._job_id
        try:
            self._revalidate()
            data = self._call_tool("result", {"id": job_id})
            summary, patch = self._parse_summary(data, allow_patch=True)
            if summary.id != job_id:
                raise ProtocolError("job id")
            self._require_live_lease()
        except RemoteError as exc:
            self._revoke_open()
            self._require_reconcile(job_id, "result_rejected")
            raise
        except (Uncertain, ProtocolError, Blocked) as exc:
            self._revoke_open()
            self._require_reconcile(job_id, "result_failed")
            raise

        self._job_status = summary.status
        if summary.status != "done":
            if summary.status in ("failed", "cancelled"):
                self._revoke_open()
                self._require_reconcile(job_id, summary.status)
            raise Blocked("repair not done")
        if patch is None:
            raise ProtocolError("patch missing")

        reconcile_attempted = False
        try:
            self._revalidate()
            digest = self._verify_patch(
                self._grant, self._deployment, self._files, patch
            )
            if not _is_hex64(digest):
                raise Blocked("patch verification")
            self._revalidate()
            # Host reconciliation here must confirm independent remote
            # teardown; finalize cannot later accept a per-lease proof.
            reconcile_attempted = True
            self._require_reconcile(job_id, "done")
            grant = self._grant
            self._registry.finalize(
                grant.principal,
                grant.project,
                grant.runner_id,
                grant.epoch,
                grant.lease_id,
                grant.generation,
                grant.deadline_ns,
                digest,
            )
        except Exception:
            self._revoke_open()
            if not reconcile_attempted:
                self._require_reconcile(job_id, "result_failure")
            raise

        self._finalized = True
        self._job_status = "done"
        verified = VerifiedResult(job_id, self._revision, patch, digest)
        self._verified = verified
        return verified

    def _cancel(self):
        if self._finalized:
            raise Blocked("lease finalized")
        if not self._start_attempted:
            self._revoke_open()
            return None
        if self._deployment is None:
            raise Blocked("deployment")

        if not self._start_accepted or self._job_id is None:
            self._revoke_open()
            self._require_reconcile(None, "cancel_uncertain_start")
            raise Uncertain("repair id unknown")

        job_id = self._job_id
        try:
            data = self._call_tool(
                "cancel", {"id": job_id}, allow_near_deadline=True
            )
            summary, _ = self._parse_summary(data, allow_patch=False)
            if summary.id != job_id:
                raise ProtocolError("job id")
        except RemoteError as exc:
            self._revoke_open()
            self._require_reconcile(job_id, "cancel_rejected")
            raise
        except (Uncertain, ProtocolError) as exc:
            self._revoke_open()
            self._require_reconcile(job_id, "cancel_uncertain")
            if type(exc) is Uncertain:
                raise
            raise Uncertain("cancel uncertain") from exc

        self._job_status = summary.status
        self._revoke_open()
        self._require_reconcile(job_id, "cancel_" + summary.status)
        return summary

    def _prove_teardown(self, proof):
        if self._finalized:
            raise Blocked("lease finalized")
        grant = self._grant
        self._registry.prove_teardown(
            grant.project,
            grant.runner_id,
            grant.epoch,
            grant.lease_id,
            proof,
        )

    def _validate_deployment(self, deployment, revision):
        if type(deployment) is not Deployment:
            raise Blocked("deployment mapping")
        if (
            type(deployment.grant) is not LeaseGrant
            or deployment.grant != self._grant
        ):
            raise Blocked("deployment lease")
        if deployment.revision != revision:
            raise Blocked("deployment revision")
        _validate_deployment_text(deployment.image, "deployment image")
        _validate_deployment_text(deployment.check, "deployment check")
        _validate_deployment_text(deployment.version, "deployment version")
        _validate_deployment_text(deployment.model, "deployment model")

    def _require_live_lease(self):
        try:
            item = self._registry.status_for(self._grant.lease_id)
        except Rejected as exc:
            raise Blocked("lease missing") from exc
        except Exception as exc:
            raise Blocked("registry status") from exc
        grant = self._grant
        actual = (
            item.principal,
            item.project,
            item.work_id,
            item.runner_id,
            item.epoch,
            item.generation,
            item.deadline_ns,
        )
        expected = (
            grant.principal,
            grant.project,
            grant.work_id,
            grant.runner_id,
            grant.epoch,
            grant.generation,
            grant.deadline_ns,
        )
        if actual != expected:
            raise Blocked("lease identity")
        if item.status != "active":
            raise Blocked("lease not active")
        if time.monotonic_ns() >= self._grant.deadline_ns:
            raise Blocked("lease expired")

    def _revalidate(self):
        if (
            self._deployment is None
            or self._files is None
            or self._revision is None
            or self._task is None
        ):
            raise Blocked("revalidation state")
        self._require_live_lease()
        try:
            deployment = self._authorize(
                self._grant, self._files, self._revision, self._task
            )
        except Exception as exc:
            raise Blocked("reauthorize") from exc
        self._validate_deployment(deployment, self._revision)
        if deployment != self._deployment:
            raise Blocked("deployment changed")
        self._require_live_lease()

    def _require_reconcile(self, job_id, outcome):
        if self._deployment is None:
            raise Blocked("deployment")
        if job_id is not None:
            _validate_job_id(job_id)
        if type(outcome) is not str or not 1 <= len(outcome) <= 64:
            raise Blocked("outcome")
        if outcome in self._reconciled:
            return
        try:
            result = self._reconcile(
                self._grant, self._deployment, job_id, outcome
            )
        except Exception as exc:
            raise Blocked("reconciliation failed") from exc
        if result is not True:
            raise Blocked("reconciliation rejected")
        self._reconciled.add(outcome)

    def _revoke_open(self):
        try:
            self._registry.revoke(self._grant.lease_id)
        except Exception:
            pass

    def _request_fits(self, name, arguments):
        payload = {
            "jsonrpc": "2.0",
            "id": 0,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        }
        try:
            encoded = json.dumps(
                payload, ensure_ascii=False, separators=(",", ":")
            ).encode("utf-8")
        except UnicodeEncodeError:
            return False
        return len(encoded) <= _MAX_REQUEST_BYTES

    def _call_tool(self, name, arguments, *, allow_near_deadline=False):
        if self._next_id >= _MAX_SAFE_INT:
            raise Blocked("request id")
        self._next_id += 1
        request_id = self._next_id
        payload = {
            "jsonrpc": "2.0",
            "id": request_id,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        }
        encoded = json.dumps(
            payload, ensure_ascii=False, separators=(",", ":")
        ).encode("utf-8")
        if len(encoded) > _MAX_REQUEST_BYTES:
            raise Blocked("request size")
        remaining_ns = self._grant.deadline_ns - time.monotonic_ns()
        required_ns = self._timeout_ms * 1_000_000
        if not allow_near_deadline and remaining_ns < required_ns:
            raise Blocked("deadline")
        if remaining_ns <= 0:
            timeout_ms = 1
        else:
            timeout_ms = min(self._timeout_ms, remaining_ns // 1_000_000)
            if timeout_ms < 1:
                timeout_ms = 1
        try:
            response = self._transport(payload, timeout_ms=timeout_ms)
        except Exception:
            raise Uncertain("transport failure") from None
        return self._validate_response(response, request_id)

    def _validate_response(self, response, request_id):
        if type(response) is not dict:
            raise ProtocolError("response shape")
        keys = set(response)
        if keys not in (
            {"jsonrpc", "id", "result"},
            {"jsonrpc", "id", "error"},
        ):
            raise ProtocolError("response shape")
        if response["jsonrpc"] != "2.0":
            raise ProtocolError("jsonrpc")
        if type(response["id"]) is not int or response["id"] != request_id:
            raise ProtocolError("response id")

        if "error" in response:
            error = response["error"]
            if type(error) is not dict or set(error) != {"code", "message"}:
                raise ProtocolError("error shape")
            code = error["code"]
            message = error["message"]
            if not _is_int(code) or not -32768 <= code <= 32767:
                raise ProtocolError("error code")
            if (
                type(message) is not str
                or not 1 <= len(message) <= _MAX_ERROR
                or "\0" in message
            ):
                raise ProtocolError("error message")
            if code == -32000 and message == "denied":
                raise RemoteError("denied")
            raise RemoteError("remote error")

        result = response["result"]
        if type(result) is not dict or set(result) != {"isError", "content"}:
            raise ProtocolError("result shape")
        is_error = result["isError"]
        content = result["content"]
        if type(is_error) is not bool:
            raise ProtocolError("isError")
        if type(content) is not list or len(content) != 1:
            raise ProtocolError("content")
        item = content[0]
        if type(item) is not dict or set(item) != {"type", "text"}:
            raise ProtocolError("content item")
        if item["type"] != "text":
            raise ProtocolError("content type")
        text = item["text"]
        if (
            type(text) is not str
            or not 1 <= len(text) <= _MAX_TOOL_TEXT
            or "\0" in text
        ):
            raise ProtocolError("content text")

        try:
            data = json.loads(
                text,
                parse_constant=_reject_json_constant,
                object_pairs_hook=_json_object,
            )
        except Exception:
            raise ProtocolError("tool json") from None
        if type(data) is not dict:
            raise ProtocolError("tool data")

        if is_error:
            if set(data) != {"error"}:
                raise ProtocolError("tool error shape")
            message = data["error"]
            if (
                type(message) is not str
                or not 1 <= len(message) <= _MAX_ERROR
                or "\0" in message
            ):
                raise ProtocolError("tool error")
            raise RemoteError("remote error")
        return data

    def _parse_summary(self, data, *, allow_patch):
        required = {"id", "status", "revision", "requests"}
        allowed = set(required)
        allowed.add("exitCode")
        if allow_patch:
            allowed.add("patch")
        keys = set(data)
        if not required <= keys or not keys <= allowed:
            raise ProtocolError("summary shape")

        job_id = data["id"]
        _validate_job_id(job_id)
        status = data["status"]
        if type(status) is not str or status not in _STATUSES:
            raise ProtocolError("status")
        revision = data["revision"]
        if revision != self._revision:
            raise ProtocolError("revision")
        requests = data["requests"]
        if (
            not _is_int(requests)
            or not 0 <= requests <= _MAX_REQUESTS
        ):
            raise ProtocolError("requests")

        exit_code = data.get("exitCode")
        if "exitCode" in data:
            if exit_code is not None and (
                not _is_int(exit_code) or not 0 <= exit_code <= 255
            ):
                raise ProtocolError("exitCode")
        if status == "done" and exit_code != 0:
            raise ProtocolError("done exitCode")

        patch = None
        if "patch" in data:
            if not allow_patch or status != "done":
                raise ProtocolError("patch scope")
            patch = data["patch"]
            if type(patch) is not str or len(patch) > _MAX_PATCH:
                raise ProtocolError("patch")
            if (
                not patch.startswith("diff --git ")
                or "\0" in patch
            ):
                raise ProtocolError("patch")
            if not patch.isascii():
                try:
                    if len(patch.encode("utf-8")) > _MAX_PATCH:
                        raise ProtocolError("patch")
                except UnicodeEncodeError:
                    raise ProtocolError("patch") from None
        if allow_patch and status == "done" and patch is None:
            raise ProtocolError("patch missing")

        return Summary(job_id, status, revision, requests, exit_code), patch
