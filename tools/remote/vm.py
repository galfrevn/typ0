"""Verify one VM file digest over SSH with pinned host attestations.

Obligations of the injected host:
- serializes access via host.serialized()
- attest(instance_id) -> Binding for the live instance
- claim_instance(grant, endpoint, binding) returns True only after host verifies
  the exact grant, a dedicated single-use VM for that grant, and authorized
  teardown against the full immutable binding; it grants cleanup duty, so no
  destructive callback may happen before this succeeds
- authorize(lease, host, port, user, known_hosts, identity, subsystem) -> bool
- request_cleanup(binding) -> bool, terminate(binding) -> bytes take the full
  pinned Binding, never a reusable instance id, so a replaced VM is never
  terminated
- cost_receipt(instance_id, lease_id) -> tuple[int, int]

max_leases must be 1. Teardown retires the whole dedicated VM runner via
registry.finalize_dedicated(grant.principal, grant.project, grant.runner_id,
grant.epoch, grant.lease_id, grant.generation, grant.deadline_ns, digest, proof).
The host must verify proof inside finalize_dedicated. If request_cleanup,
terminate, or cost_receipt fails or returns an invalid shape, cleanup or
accounting is uncertain and the host must accept registry.disconnect plus
registry.revoke as containment; finalize_dedicated is not called.
"""
from __future__ import annotations

from dataclasses import dataclass

from .ssh import verify_snapshot

__all__ = ("Binding", "VmError", "verify_vm_file")

_HEX = frozenset("0123456789abcdef")

_SAFE_VM_ERRORS = frozenset({
    "binding type",
    "instance",
    "boot",
    "image digest",
    "image version",
    "network isolation",
    "resource ceiling",
    "authorize",
    "result",
    "result digest",
    "result wall",
    "result cost",
    "lease",
    "expected binding",
    "claim",
    "finalize",
})


class VmError(RuntimeError):
    pass


@dataclass(frozen=True)
class Binding:
    instance_id: str
    boot_id: str
    image_digest: str
    image_version: str
    network_isolated: bool
    resource_ceiling: tuple


def _text(value, limit):
    return type(value) is str and 1 <= len(value) <= limit


def _binding(value, instance_id):
    if type(value) is not Binding:
        raise VmError("binding type")
    if value.instance_id != instance_id or not _text(value.instance_id, 128):
        raise VmError("instance")
    if not _text(value.boot_id, 128):
        raise VmError("boot")
    digest = value.image_digest
    if (
        type(digest) is not str
        or len(digest) != 64
        or any(c not in _HEX for c in digest)
    ):
        raise VmError("image digest")
    version = value.image_version
    if (
        not _text(version, 64)
        or version.casefold() in ("latest", "any")
        or any(c in version for c in "*^~<>")
    ):
        raise VmError("image version")
    if value.network_isolated is not True:
        raise VmError("network isolation")
    ceiling = value.resource_ceiling
    if type(ceiling) is not tuple or not 1 <= len(ceiling) <= 32:
        raise VmError("resource ceiling")
    if any(type(x) is not int or x < 0 for x in ceiling):
        raise VmError("resource ceiling")
    return value


def _fresh(host, instance_id):
    return _binding(host.attest(instance_id), instance_id)


def _public_error(exc):
    if type(exc) is VmError:
        text = str(exc)
        if text == "binding changed" or text in _SAFE_VM_ERRORS:
            return VmError(text)
        return VmError("verification failed")
    cause = getattr(exc, "__cause__", None)
    if cause is None and not getattr(exc, "__suppress_context__", False):
        cause = getattr(exc, "__context__", None)
    if type(cause) is VmError and str(cause) == "binding changed":
        return VmError("binding changed")
    return VmError("verification failed")


def _authorize(host, instance_id, pinned, *args):
    if _fresh(host, instance_id) != pinned:
        raise VmError("binding changed")
    if host.authorize(*args) is not True:
        raise VmError("authorize")
    return True


def _check_result(result):
    if type(result) is not dict:
        raise VmError("result")
    digest = result.get("digest")
    if (
        type(digest) is not str
        or len(digest) != 64
        or any(c not in _HEX for c in digest)
    ):
        raise VmError("result digest")
    wall = result.get("wall_ns")
    if type(wall) is not int or wall < 0:
        raise VmError("result wall")
    costs = result.get("process_costs")
    if type(costs) is not dict:
        raise VmError("result cost")
    for key in ("cpu_user_ns", "cpu_system_ns", "cpu_total_ns"):
        value = costs.get(key)
        if type(value) is not int or value < 0:
            raise VmError("result cost")


def _lease_issued(registry, grant):
    try:
        ready = registry.verify_dedicated_claim(grant)
    except Exception as exc:
        raise VmError("lease") from exc
    if ready is not True:
        raise VmError("lease")
    return True


def _finish(host, grant, pinned, uncertain):
    try:
        if host.request_cleanup(pinned) is not True:
            uncertain.append("cleanup")
    except Exception:
        uncertain.append("cleanup")
    proof = None
    try:
        value = host.terminate(pinned)
        if type(value) is not bytes or not 1 <= len(value) <= 4096:
            raise VmError("termination proof")
        proof = value
    except Exception:
        uncertain.append("termination")
    receipt = None
    try:
        value = host.cost_receipt(pinned.instance_id, grant.lease_id)
        if (
            type(value) is tuple
            and len(value) == 2
            and all(type(x) is int and x >= 0 for x in value)
        ):
            receipt = value
        else:
            uncertain.append("cost")
    except Exception:
        uncertain.append("cost")
    return proof, receipt


def _contain(registry, grant, uncertain):
    blocked = False
    try:
        registry.disconnect(
            grant.principal, grant.project, grant.runner_id, grant.epoch
        )
        blocked = True
    except Exception:
        pass
    try:
        registry.revoke(grant.lease_id)
        blocked = True
    except Exception:
        pass
    if not blocked:
        uncertain.append("contain")


def verify_vm_file(
    host,
    registry,
    grant,
    endpoint,
    snapshot,
    *,
    expected_binding,
    cost=None,
):
    if type(expected_binding) is not Binding:
        raise VmError("expected binding")
    instance_id = expected_binding.instance_id
    if not _text(instance_id, 128):
        raise VmError("instance")
    limits = getattr(grant, "limits", None)
    if getattr(limits, "max_leases", None) != 1:
        raise VmError("max_leases")

    with host.serialized():
        uncertain = []
        result = None
        error = None
        proof = None
        receipt = None
        claimed = False
        pinned = None
        try:
            pinned = _fresh(host, instance_id)
            if expected_binding != pinned:
                raise VmError("expected binding")
            _lease_issued(registry, grant)
            if host.claim_instance(grant, endpoint, pinned) is not True:
                raise VmError("claim")
            claimed = True
            result = verify_snapshot(
                endpoint,
                registry,
                grant,
                snapshot,
                lambda *args: _authorize(host, instance_id, pinned, *args),
                cost=cost,
                defer_finalize=True,
            )
            if _fresh(host, instance_id) != pinned:
                raise VmError("binding changed")
            _check_result(result)
        except Exception as exc:
            error = exc
        finally:
            if claimed:
                proof, receipt = _finish(host, grant, pinned, uncertain)
        if claimed:
            if error is None and not uncertain:
                try:
                    if registry.finalize_dedicated(
                        grant.principal, grant.project, grant.runner_id,
                        grant.epoch, grant.lease_id, grant.generation,
                        grant.deadline_ns, result["digest"], proof,
                    ) is not True:
                        raise VmError("finalize")
                except Exception as exc:
                    error = exc
                    uncertain.append("finalize")
            if error is not None or uncertain:
                _contain(registry, grant, uncertain)
        if error is not None:
            if uncertain:
                raise VmError("uncertain: " + ",".join(uncertain)) from None
            raise _public_error(error) from None
        if uncertain:
            raise VmError("uncertain: " + ",".join(uncertain)) from None
        result["cost_receipt"] = receipt
        return result
