from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
import time
from typing import Optional

from .runners import (
    RunnerRegistry, LeaseGrant, Rejected, Stale, Expired,
    _snapshot_path,
)

__all__ = ("KubernetesAdapter", "ExecMetrics")

KUBECTL_VERSION = "v1.32.2"
FIXED_OPERATION = "exec-sha256sum"
FIXED_COMMAND = "sha256sum"
TERMINATED_STATE = "terminated"

_MAX_INT = (1 << 63) - 1
_MAX_REPLY = 512
_MAX_PROOF = 4096

_ALNUM = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"
_DIGITS = frozenset("0123456789")
_HEX = frozenset("0123456789abcdef")
_HEX_UP = frozenset("0123456789abcdefABCDEF")
_DNS_LABEL = frozenset(_ALNUM + "-")
_DNS_SUB = frozenset(_ALNUM + "-.")
_IDENT = frozenset(_ALNUM + "_.:-")
_PRINCIPAL = frozenset(_ALNUM + "@._:+-")
_ID_VALUE = frozenset(_ALNUM + ":/._@+=-")
_PATH_CHARS = frozenset(_ALNUM + "._/-")
_VERSION_CHARS = frozenset(_ALNUM + ".+-_")
_NS_LABEL = frozenset("abcdefghijklmnopqrstuvwxyz0123456789-")


@dataclass(frozen=True)
class ExecMetrics:
    principal: str
    project: str
    runner_id: str
    epoch: int
    lease_id: str
    generation: int
    deadline_ns: int
    wall_ns: Optional[int]
    cpu_ns: Optional[int]
    memory_byte_ns: Optional[int]
    output_bytes: Optional[int]
    cost_fields: Optional[tuple]


def _text(value, name, low, high, allowed):
    if type(value) is not str or not low <= len(value) <= high:
        raise Rejected(name)
    if any(c not in allowed for c in value):
        raise Rejected(name)
    return value


def _int_range(value, name, low, high):
    if type(value) is not int or value < low or value > high:
        raise Rejected(name)
    return value


def _hex64(value, name):
    if type(value) is not str or len(value) != 64:
        raise Rejected(name)
    if any(c not in _HEX for c in value):
        raise Rejected(name)
    return value


def _namespace(value):
    if type(value) is not str or not 1 <= len(value) <= 63:
        raise Rejected("namespace")
    if any(c not in _NS_LABEL for c in value):
        raise Rejected("namespace")
    if value[0] == "-" or value[-1] == "-":
        raise Rejected("namespace")
    return value


def _dns_label(value, name, high=63):
    _text(value, name, 1, high, _DNS_LABEL)
    if value[0] not in _ALNUM or value[-1] not in _ALNUM:
        raise Rejected(name)
    return value


def _dns_subdomain(value, name, high=253):
    _text(value, name, 1, high, _DNS_SUB)
    if value[0] not in _ALNUM or value[-1] not in _ALNUM:
        raise Rejected(name)
    if ".." in value:
        raise Rejected(name)
    return value


def _pod_uid(value):
    if type(value) is not str or not 1 <= len(value) <= 64:
        raise Rejected("pod_uid")
    for c in value:
        if c != "-" and c not in _HEX_UP:
            raise Rejected("pod_uid")
    return value


def _resource_version(value):
    if type(value) is not str or not 1 <= len(value) <= 64:
        raise Rejected("resource_version")
    if any(c not in _DIGITS for c in value):
        raise Rejected("resource_version")
    return value


def _image_ref(value, name):
    if type(value) is not str or not 1 <= len(value) <= 512:
        raise Rejected(name)
    if any(c not in _ID_VALUE for c in value):
        raise Rejected(name)
    if ":" not in value:
        raise Rejected(name)
    return value


def _kube_version(value):
    if type(value) is not str or not 1 <= len(value) <= 64:
        raise Rejected("kube_version")
    if any(c not in _VERSION_CHARS for c in value):
        raise Rejected("kube_version")
    if value[0] != "v":
        raise Rejected("kube_version")
    return value


@dataclass(frozen=True)
class _Binding:
    principal: str
    project: str
    runner_id: str
    epoch: int
    namespace: str
    pod_name: str
    container_name: str
    pod_uid: str
    pod_resource_version: str
    container_id: str
    image_id: str
    kube_version: str


_BINDING_KEYS = frozenset((
    "principal", "project", "runner_id", "epoch",
    "namespace", "pod_name", "container_name",
    "pod_uid", "pod_resource_version",
    "container_id", "image_id", "kube_version",
))


def _parse_binding(raw):
    if type(raw) is not dict or set(raw.keys()) != _BINDING_KEYS:
        raise Rejected("binding")
    return _Binding(
        principal=_text(raw["principal"], "principal", 1, 256, _PRINCIPAL),
        project=_text(raw["project"], "project", 1, 128, _IDENT),
        runner_id=_text(raw["runner_id"], "runner_id", 1, 128, _IDENT),
        epoch=_int_range(raw["epoch"], "epoch", 1, _MAX_INT),
        namespace=_namespace(raw["namespace"]),
        pod_name=_dns_subdomain(raw["pod_name"], "pod_name"),
        container_name=_dns_label(raw["container_name"], "container_name"),
        pod_uid=_pod_uid(raw["pod_uid"]),
        pod_resource_version=_resource_version(raw["pod_resource_version"]),
        container_id=_image_ref(raw["container_id"], "container_id"),
        image_id=_image_ref(raw["image_id"], "image_id"),
        kube_version=_kube_version(raw["kube_version"]),
    )


_META_KEYS = frozenset((
    "namespace", "pod_name", "pod_uid", "resource_version",
    "container_name", "container_id", "image_id", "kube_version",
))


def _parse_metadata(raw):
    if type(raw) is not dict or set(raw.keys()) != _META_KEYS:
        raise Rejected("metadata")
    return {
        "namespace": _namespace(raw["namespace"]),
        "pod_name": _dns_subdomain(raw["pod_name"], "pod_name"),
        "pod_uid": _pod_uid(raw["pod_uid"]),
        "resource_version": _resource_version(raw["resource_version"]),
        "container_name": _dns_label(raw["container_name"], "container_name"),
        "container_id": _image_ref(raw["container_id"], "container_id"),
        "image_id": _image_ref(raw["image_id"], "image_id"),
        "kube_version": _kube_version(raw["kube_version"]),
    }


def _check_meta_matches(meta, binding):
    if (
        meta["namespace"] != binding.namespace
        or meta["pod_name"] != binding.pod_name
        or meta["pod_uid"] != binding.pod_uid
        or meta["resource_version"] != binding.pod_resource_version
        or meta["container_name"] != binding.container_name
        or meta["container_id"] != binding.container_id
        or meta["image_id"] != binding.image_id
        or meta["kube_version"] != binding.kube_version
    ):
        raise Rejected("pod metadata")


def _expected_exec_argv(namespace, pod_name, container_name):
    return (
        "kubectl", "exec",
        "--namespace", namespace,
        pod_name,
        "--container", container_name,
        "--stdin",
        "--tty=false",
        "--quiet",
        "--",
        FIXED_COMMAND,
    )


def _check_exec_argv(argv, namespace, pod_name, container_name):
    if type(argv) is not tuple:
        raise Rejected("exec argv")
    expected = _expected_exec_argv(namespace, pod_name, container_name)
    if len(argv) != len(expected):
        raise Rejected("exec argv")
    if any(type(x) is not str for x in argv):
        raise Rejected("exec argv")
    first = argv[0]
    if type(first) is not str or not 1 <= len(first) <= 256:
        raise Rejected("exec argv")
    if any(c not in _PATH_CHARS for c in first):
        raise Rejected("exec argv")
    if first != "kubectl" and not first.endswith("/kubectl"):
        raise Rejected("exec argv")
    if ".." in first.split("/"):
        raise Rejected("exec argv")
    if argv[1:] != expected[1:]:
        raise Rejected("exec argv")


def _parse_sha256_reply(reply, expected_hex):
    if type(reply) is not bytes:
        raise Rejected("exec reply")
    if not 1 <= len(reply) <= _MAX_REPLY:
        raise Rejected("exec reply")
    try:
        text = reply.decode("ascii")
    except UnicodeDecodeError as exc:
        raise Rejected("exec reply") from exc
    if "\x00" in text:
        raise Rejected("exec reply")
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if len(lines) != 1:
        raise Rejected("exec reply")
    tokens = lines[0].split()
    if not tokens or len(tokens) > 2:
        raise Rejected("exec reply")
    digest = tokens[0]
    if len(digest) != 64:
        raise Rejected("exec reply")
    if any(c not in _HEX for c in digest):
        raise Rejected("exec reply")
    if digest.encode("ascii") != expected_hex:
        raise Rejected("snapshot digest")
    if len(tokens) == 2 and tokens[1] != "-":
        raise Rejected("exec reply")
    return digest


_METRIC_KEYS = frozenset((
    "wall_ns", "cpu_ns", "memory_byte_ns", "output_bytes", "cost_fields",
))


def _parse_metrics(raw):
    if type(raw) is not dict:
        raise Rejected("metrics")
    if not set(raw.keys()) <= _METRIC_KEYS:
        raise Rejected("metrics")
    out = {}
    for key in ("wall_ns", "cpu_ns", "memory_byte_ns", "output_bytes"):
        value = raw.get(key)
        if value is None:
            out[key] = None
        else:
            out[key] = _int_range(value, key, 0, _MAX_INT)
    cf = raw.get("cost_fields")
    if cf is None:
        out["cost_fields"] = None
    else:
        if type(cf) is not dict or len(cf) > 64:
            raise Rejected("cost_fields")
        pairs = []
        for name, value in cf.items():
            _text(name, "cost_fields", 1, 64, _IDENT)
            if type(value) is int:
                _int_range(value, "cost_fields", 0, _MAX_INT)
                pairs.append((name, value))
            elif type(value) is str:
                if not 1 <= len(value) <= 128:
                    raise Rejected("cost_fields")
                if any(not 32 <= ord(c) <= 126 for c in value):
                    raise Rejected("cost_fields")
                pairs.append((name, value))
            else:
                raise Rejected("cost_fields")
        pairs.sort()
        out["cost_fields"] = tuple(pairs)
    return out


def _validate_files(files, limits):
    if type(files) is not tuple or not 1 <= len(files) <= limits.max_files:
        raise Rejected("files")
    seen = set()
    total = 0
    validated = []
    for entry in files:
        if type(entry) is not tuple or len(entry) != 2:
            raise Rejected("files")
        path, payload = entry
        path = _snapshot_path(path)
        if type(payload) is not bytes:
            raise Rejected("payload")
        size = len(payload)
        if size > limits.max_bytes:
            raise Rejected("payload size")
        total += size
        if total > limits.max_bytes:
            raise Rejected("payload size")
        folded = path.casefold()
        if folded in seen:
            raise Rejected("duplicate path")
        seen.add(folded)
        validated.append((path, payload))
    validated.sort(key=lambda item: item[0])
    return validated


def _status_tuple(s):
    return (
        s.principal, s.project, s.runner_id, s.epoch,
        s.lease_id, s.generation, s.deadline_ns,
    )


def _attr(transport, name, callable_needed=False):
    try:
        value = getattr(transport, name)
    except AttributeError as exc:
        raise Rejected("transport") from exc
    if callable_needed and not callable(value):
        raise Rejected("transport")
    return value


_OBS_KEYS = frozenset((
    "principal", "project", "runner_id", "epoch", "lease_id",
    "generation", "deadline_ns", "operation", "state", "observed_at_ns",
))


def _validate_observation(obs, tupl):
    if type(obs) is not dict or set(obs.keys()) != _OBS_KEYS:
        raise Rejected("observation")
    principal = _text(obs["principal"], "principal", 1, 256, _PRINCIPAL)
    project = _text(obs["project"], "project", 1, 128, _IDENT)
    runner_id = _text(obs["runner_id"], "runner_id", 1, 128, _IDENT)
    epoch = _int_range(obs["epoch"], "epoch", 1, _MAX_INT)
    lease_id = _hex64(obs["lease_id"], "lease_id")
    generation = _int_range(obs["generation"], "generation", 1, _MAX_INT)
    deadline_ns = _int_range(obs["deadline_ns"], "deadline_ns", 1, _MAX_INT)
    observed_at_ns = _int_range(obs["observed_at_ns"], "observed_at_ns", 0, _MAX_INT)
    if (principal, project, runner_id, epoch, lease_id, generation, deadline_ns) != tupl:
        raise Rejected("observation identity")
    if obs["operation"] != FIXED_OPERATION:
        raise Rejected("observation operation")
    if obs["state"] != TERMINATED_STATE:
        raise Rejected("observation state")
    return (
        principal, project, runner_id, epoch, lease_id, generation,
        deadline_ns, FIXED_OPERATION, TERMINATED_STATE, observed_at_ns,
    )


def _observation_proof(norm):
    parts = (
        b"teardown-proof-1",
        norm[0].encode("ascii"),
        norm[1].encode("ascii"),
        norm[2].encode("ascii"),
        str(norm[3]).encode("ascii"),
        norm[4].encode("ascii"),
        str(norm[5]).encode("ascii"),
        str(norm[6]).encode("ascii"),
        norm[7].encode("ascii"),
        norm[8].encode("ascii"),
        str(norm[9]).encode("ascii"),
    )
    return b"\x00".join(parts) + b"\x00"


class KubernetesAdapter:
    """Optional adapter over RunnerRegistry with a host-supplied transport.

    Disabled unless a trusted authenticated transport is supplied. The
    transport is the sole cluster boundary. It never shells out or creates
    cluster resources. It confirms live authorization before transport
    calls, performs exact metadata GETs before and after the fixed
    sha256sum exec, and revokes on any error after confirmation. Pending
    cleanup is process-local and not persisted.
    """

    def __init__(self, registry, transport=None, *, now=None):
        if not isinstance(registry, RunnerRegistry):
            raise Rejected("registry")
        clock = time.monotonic_ns if now is None else now
        if not callable(clock):
            raise Rejected("clock")
        self._registry = registry
        self._transport = transport
        self._clock = clock
        self._unknown = set()
        self._selected = {}
        self._pending_prune_at = 64

    @property
    def enabled(self):
        return self._transport is not None

    def _require_enabled(self):
        if self._transport is None:
            raise Rejected("adapter disabled")

    def _now(self):
        try:
            value = self._clock()
        except Exception as exc:
            raise Rejected("clock") from exc
        if type(value) is not int or value < 0:
            raise Rejected("clock")
        return value

    def _check_deadline(self, deadline_ns):
        _int_range(deadline_ns, "deadline_ns", 1, _MAX_INT)
        if self._now() >= deadline_ns:
            raise Expired("lease deadline")

    def _check_kubectl(self, transport):
        version = _attr(transport, "kubectl_version")
        if version != KUBECTL_VERSION:
            raise Rejected("kubectl version")

    def _binding(self):
        get = _attr(self._transport, "binding", callable_needed=True)
        try:
            raw = get()
        except Exception as exc:
            raise Rejected("binding transport") from exc
        return _parse_binding(raw)

    def _metadata(self, binding):
        get = _attr(self._transport, "get_pod_metadata", callable_needed=True)
        try:
            raw = get(binding.namespace, binding.pod_name)
        except Exception as exc:
            raise Rejected("metadata transport") from exc
        return _parse_metadata(raw)

    def _check_argv(self, binding):
        fn = _attr(self._transport, "fixed_exec_argv", callable_needed=True)
        try:
            argv = fn(binding.namespace, binding.pod_name, binding.container_name)
        except Exception as exc:
            raise Rejected("exec argv transport") from exc
        _check_exec_argv(
            argv, binding.namespace, binding.pod_name, binding.container_name
        )

    def _grant_identity(self, grant):
        return (
            grant.lease_id, grant.principal, grant.project, grant.work_id,
            grant.runner_id, grant.epoch, grant.generation,
            grant.deadline_ns, grant.limits,
        )

    def _prune_selected(self):
        for lease_id in tuple(self._selected):
            try:
                s = self._registry.status_for(lease_id)
            except Rejected:
                self._selected.pop(lease_id, None)
                continue
            if s.status not in ("issued", "active"):
                self._selected.pop(lease_id, None)

    def _remember_selection(self, grant, binding):
        if len(self._unknown) >= self._pending_prune_at:
            self._prune_pending()
            self._pending_prune_at = max(64, len(self._unknown) * 2)
        self._prune_selected()
        self._selected[grant.lease_id] = (
            self._grant_identity(grant), binding,
        )

    def _require_live_active(self, grant):
        try:
            s = self._registry.status_for(grant.lease_id)
        except Rejected:
            raise Stale("lease not active") from None
        if (
            s.principal != grant.principal
            or s.project != grant.project
            or s.work_id != grant.work_id
            or s.runner_id != grant.runner_id
            or s.epoch != grant.epoch
            or s.generation != grant.generation
            or s.deadline_ns != grant.deadline_ns
            or s.status != "active"
        ):
            raise Stale("lease not active")
        self._check_deadline(grant.deadline_ns)

    def _status_for(self, lease_id):
        try:
            return self._registry.status_for(lease_id)
        except Rejected as exc:
            raise Stale("lease_id") from exc

    def _prune_pending(self):
        for tupl in tuple(self._unknown):
            try:
                s = self._registry.status_for(tupl[4])
            except Rejected:
                self._unknown.discard(tupl)
                continue
            if s.status in ("torn_down", "finalized"):
                self._unknown.discard(tupl)

    def _mark_pending(self, s):
        self._unknown.add(_status_tuple(s))
        self._selected.pop(s.lease_id, None)

    def _revoke_confirmed(self, lease_id):
        try:
            self.revoke(lease_id)
        except BaseException:
            pass

    def register(self, principal, project, runner_id, epoch,
                 capabilities, version, limits):
        self._require_enabled()
        self._check_kubectl(self._transport)
        binding = self._binding()
        self._check_argv(binding)
        if (
            binding.principal, binding.project, binding.runner_id, binding.epoch
        ) != (principal, project, runner_id, epoch):
            raise Rejected("binding identity")
        return self._registry.register(
            principal, project, runner_id, epoch,
            capabilities, version, limits,
        )

    def select(self, principal, project, work_id, runner_id, epoch,
               pinned_version, required, limits, snapshot, ttl_ms):
        self._require_enabled()
        self._check_kubectl(self._transport)
        binding = self._binding()
        self._check_argv(binding)
        if (
            binding.principal, binding.project, binding.runner_id, binding.epoch
        ) != (principal, project, runner_id, epoch):
            raise Rejected("binding identity")
        grant = self._registry.select(
            principal, project, work_id, runner_id, epoch,
            pinned_version, required, limits, snapshot, ttl_ms,
        )
        self._remember_selection(grant, binding)
        return grant

    def verify_and_confirm(self, grant, files):
        """Confirm live authorization before any transport call.

        The host serializes registry access. The grant must match one
        selected by this adapter, and the transport binding must equal the
        immutable binding pinned during selection. The lease must remain the
        same live active lease immediately before and after the exec. On any
        error after confirmation the lease is revoked. A successful active
        lease is left for explicit host finalize.
        """
        self._require_enabled()
        if type(grant) is not LeaseGrant:
            raise Rejected("grant")
        self._prune_selected()
        selected = self._selected.get(grant.lease_id)
        if selected is None or selected[0] != self._grant_identity(grant):
            raise Rejected("grant not selected")
        pinned = selected[1]
        if (
            pinned.principal, pinned.project, pinned.runner_id, pinned.epoch
        ) != (
            grant.principal, grant.project, grant.runner_id, grant.epoch
        ):
            raise Rejected("binding identity")
        if type(files) is not tuple:
            raise Rejected("files")
        validated = _validate_files(files, grant.limits)
        local = sha256()
        payload_all = b"".join(_payload for _path, _payload in validated)
        local.update(payload_all)
        expected_hex = local.hexdigest().encode("ascii")

        confirmed = False
        try:
            self._registry.confirm_bytes(grant, files)
            confirmed = True
            self._check_kubectl(self._transport)
            if self._binding() != pinned:
                raise Rejected("binding changed")
            self._check_argv(pinned)
            pre = self._metadata(pinned)
            _check_meta_matches(pre, pinned)
            self._check_kubectl(self._transport)
            if self._binding() != pinned:
                raise Rejected("binding changed")
            self._check_argv(pinned)
            exec_fn = _attr(
                self._transport, "exec_sha256sum_stdin", callable_needed=True
            )
            self._require_live_active(grant)
            result = exec_fn(
                pinned.namespace, pinned.pod_name, pinned.container_name,
                pinned.container_id, pinned.image_id,
                payload_all, grant.deadline_ns,
            )
            self._require_live_active(grant)
            if type(result) is not tuple or len(result) != 2:
                raise Rejected("exec result")
            reply, raw_metrics = result
            _parse_sha256_reply(reply, expected_hex)
            metrics = _parse_metrics(raw_metrics)
            if metrics["output_bytes"] is not None:
                # Supplied output_bytes is exact raw command stdout bytes.
                if metrics["output_bytes"] != len(reply):
                    raise Rejected("output_bytes")
            self._check_deadline(grant.deadline_ns)
            post = self._metadata(pinned)
            _check_meta_matches(post, pinned)
            for key in ("pod_uid", "resource_version", "container_id", "image_id"):
                if pre[key] != post[key]:
                    raise Rejected("pod changed")
            self._check_kubectl(self._transport)
            if self._binding() != pinned:
                raise Rejected("binding changed")
            self._check_argv(pinned)
            self._require_live_active(grant)
            return ExecMetrics(
                principal=grant.principal,
                project=grant.project,
                runner_id=grant.runner_id,
                epoch=grant.epoch,
                lease_id=grant.lease_id,
                generation=grant.generation,
                deadline_ns=grant.deadline_ns,
                wall_ns=metrics["wall_ns"],
                cpu_ns=metrics["cpu_ns"],
                memory_byte_ns=metrics["memory_byte_ns"],
                output_bytes=metrics["output_bytes"],
                cost_fields=metrics["cost_fields"],
            )
        except BaseException:
            if confirmed:
                self._revoke_confirmed(grant.lease_id)
            raise

    def revoke(self, lease_id):
        self._require_enabled()
        lease_id = _hex64(lease_id, "lease_id")
        found = self._status_for(lease_id)
        tupl = _status_tuple(found)
        if found.status == "torn_down":
            self._selected.pop(lease_id, None)
            self._unknown.discard(tupl)
            raise Stale("lease torn down")
        self._registry.revoke(lease_id)
        self._mark_pending(found)
        self._check_kubectl(self._transport)
        request = _attr(self._transport, "request_revocation", callable_needed=True)
        try:
            accepted = request(tupl, found.deadline_ns)
        except Exception:
            accepted = False
        return accepted is True

    def disconnect(self, principal, project, runner_id, epoch):
        self._require_enabled()
        live = [
            s for s in self._registry.status()
            if (
                s.principal == principal
                and s.project == project
                and s.runner_id == runner_id
                and s.epoch == epoch
                and s.status in ("issued", "active")
            )
        ]
        self._registry.disconnect(principal, project, runner_id, epoch)
        for s in live:
            self._mark_pending(s)
        self._check_kubectl(self._transport)
        request = _attr(self._transport, "request_revocation", callable_needed=True)
        all_ok = True
        for s in live:
            tupl = _status_tuple(s)
            try:
                accepted = request(tupl, s.deadline_ns)
            except Exception:
                accepted = False
            if accepted is True:
                continue
            all_ok = False
        return all_ok

    def observe_teardown(self, principal, project, runner_id, epoch, lease_id):
        self._require_enabled()
        lease_id = _hex64(lease_id, "lease_id")
        found = self._status_for(lease_id)
        if (
            found.principal, found.project, found.runner_id, found.epoch
        ) != (principal, project, runner_id, epoch):
            raise Stale("lease identity")
        tupl = _status_tuple(found)
        if found.status == "torn_down":
            self._selected.pop(lease_id, None)
            self._unknown.discard(tupl)
            return True
        if found.status == "finalized":
            self._selected.pop(lease_id, None)
            raise Rejected("lease finalized")
        if found.status not in ("revoked", "expired"):
            raise Rejected("lease not revoked")
        self._mark_pending(found)
        self._check_kubectl(self._transport)
        observe = _attr(
            self._transport, "observe_termination", callable_needed=True
        )
        try:
            obs = observe(tupl, found.deadline_ns)
        except Exception as exc:
            raise Rejected("observe transport") from exc
        if obs is None:
            return False
        norm = _validate_observation(obs, tupl)
        proof = _observation_proof(norm)
        if not 1 <= len(proof) <= _MAX_PROOF:
            raise Rejected("proof")
        self._registry.prove_teardown(project, runner_id, epoch, lease_id, proof)
        self._selected.pop(lease_id, None)
        self._unknown.discard(tupl)
        return True

    def pending_cleanup(self):
        """Return process-local pending cleanup entries.

        Pending entries are process-local and not persisted. A transport ACK
        alone is not teardown proof. The host serializes registry access.
        """
        self._prune_pending()
        return tuple(sorted(self._unknown))

    def status(self):
        self._prune_selected()
        return self._registry.status()
