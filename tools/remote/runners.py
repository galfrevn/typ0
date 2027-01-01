from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from hashlib import sha256
import time

__all__ = (
    "RunnerRegistry", "Limits", "LeaseGrant", "LeaseStatus",
    "RunnerError", "Rejected", "Stale", "Conflict", "Expired",
)


class RunnerError(ValueError):
    pass


class Rejected(RunnerError):
    pass


class Stale(RunnerError):
    pass


class Conflict(RunnerError):
    pass


class Expired(RunnerError):
    pass


_ASCII = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"
_IDENT = frozenset(_ASCII + "_.:-")
_PRINCIPAL = frozenset(_ASCII + "@._:+-")
_VERSION = frozenset(_ASCII + "._+-")
_HEX = frozenset("0123456789abcdef")
_CAP_CHARS = frozenset(_ASCII + "_.:-")
_PATH_COMP = frozenset(_ASCII + "_.-")
_SECRET_WORDS = (
    "password", "passwd", "secret", "token", "credential", "api_key",
    "apikey", "private_key", "authorization", "bearer", "cookie",
)
_SECRET_PREFIXES = (
    "sk-", "pk-", "ghp_", "github_pat_", "akia", "xoxb-", "xoxp-",
    "glpat-", "aiza",
)
_DENY_PATH = frozenset((
    "hook", "hooks", "private", "corpus", "corpora", "secret", "secrets",
    "credential", "credentials", "build", "vendor", "node_modules",
))
_SECRET_EXT = (".env", ".pem", ".key", ".p12", ".pfx")
_MAX_FILES = 4096
_MAX_BYTES = 64 * 1024 * 1024
_MAX_TTL_MS = 24 * 60 * 60 * 1000
_MAX_LEASES = 1024
_MAX_INT = (1 << 63) - 1
_MAX_COMPLETED_RETENTION = 128


def _range(value, name, low, high):
    if type(value) is not int or value < low or value > high:
        raise Rejected(name)
    return value


def _credential_text(text):
    low = text.casefold()
    if any(word in low for word in _SECRET_WORDS):
        raise Rejected("credential transport")
    if low.startswith(_SECRET_PREFIXES):
        raise Rejected("credential transport")


def _ident(value, name):
    if type(value) is not str or not 1 <= len(value) <= 128:
        raise Rejected(name)
    if any(c not in _IDENT for c in value) or ".." in value:
        raise Rejected(name)
    _credential_text(value)
    return value


def _principal(value):
    if type(value) is not str or not 1 <= len(value) <= 256:
        raise Rejected("principal")
    if any(c not in _PRINCIPAL for c in value):
        raise Rejected("principal")
    _credential_text(value)
    return value


def _version(value):
    if type(value) is not str or not 1 <= len(value) <= 64:
        raise Rejected("version")
    if any(c not in _VERSION for c in value):
        raise Rejected("version")
    if value.casefold() in ("latest", "any") or any(c in value for c in "*^~<>"):
        raise Rejected("pinned version")
    _credential_text(value)
    return value


def _hex64(value, name):
    if type(value) is not str or len(value) != 64:
        raise Rejected(name)
    if any(c not in _HEX for c in value):
        raise Rejected(name)
    return value


def _capabilities(value, name):
    if type(value) not in (tuple, frozenset):
        raise Rejected(name)
    if len(value) > 64:
        raise Rejected(name)
    out = set()
    for item in value:
        if type(item) is not str or not 1 <= len(item) <= 64:
            raise Rejected(name)
        if any(c not in _CAP_CHARS for c in item):
            raise Rejected(name)
        _credential_text(item)
        if item in out:
            raise Rejected(name)
        out.add(item)
    return frozenset(out)


def _snapshot_path(value):
    if type(value) is not str or not 1 <= len(value) <= 512:
        raise Rejected("snapshot path")
    if value.startswith("/") or "\\" in value:
        raise Rejected("snapshot path")
    parts = value.split("/")
    if not parts or len(parts) > 32:
        raise Rejected("snapshot path")
    low_parts = value.casefold().split("/")
    for index, comp in enumerate(parts):
        if not comp or len(comp) > 128:
            raise Rejected("snapshot path")
        if comp[0] not in _ASCII + "_" or any(c not in _PATH_COMP for c in comp):
            raise Rejected("snapshot path")
        if comp.endswith(".") or comp in (".", ".."):
            raise Rejected("snapshot path")
        low = low_parts[index]
        if low in _DENY_PATH or "/".join(low_parts[:index + 1]) == "":
            raise Rejected("snapshot path")
    low = value.casefold()
    _credential_text(low)
    name = low_parts[-1]
    stem = name.rsplit(".", 1)[0] if "." in name else name
    if name == "env" or name.startswith(("dockerfile", "makefile")):
        raise Rejected("snapshot path")
    if name.endswith(_SECRET_EXT):
        raise Rejected("snapshot path")
    if any(word in stem for word in ("password", "secret", "token", "credential")):
        raise Rejected("snapshot path")
    return value


def _manifest(value, max_files, max_bytes):
    if type(value) is not tuple or not 1 <= len(value) <= max_files:
        raise Rejected("snapshot manifest")
    out = []
    seen = set()
    total = 0
    previous = None
    for entry in value:
        if type(entry) is not tuple or len(entry) != 3:
            raise Rejected("snapshot manifest")
        path, size, digest = entry
        path = _snapshot_path(path)
        size = _range(size, "snapshot size", 0, max_bytes)
        digest = _hex64(digest, "snapshot hash")
        folded = path.casefold()
        if folded in seen:
            raise Rejected("snapshot manifest duplicate")
        seen.add(folded)
        if previous is not None and path <= previous:
            raise Rejected("snapshot manifest order")
        previous = path
        total += size
        if total > max_bytes:
            raise Rejected("snapshot manifest size")
        out.append((path, size, digest))
    return tuple(out)


@dataclass(frozen=True)
class Limits:
    max_files: int
    max_bytes: int
    max_ttl_ms: int
    max_leases: int

    def __post_init__(self):
        _range(self.max_files, "max_files", 1, _MAX_FILES)
        _range(self.max_bytes, "max_bytes", 1, _MAX_BYTES)
        _range(self.max_ttl_ms, "max_ttl_ms", 1, _MAX_TTL_MS)
        _range(self.max_leases, "max_leases", 1, _MAX_LEASES)


@dataclass(frozen=True)
class LeaseGrant:
    lease_id: str
    principal: str
    project: str
    work_id: str
    runner_id: str
    epoch: int
    generation: int
    deadline_ns: int
    snapshot: tuple
    limits: Limits


@dataclass(frozen=True)
class LeaseStatus:
    lease_id: str
    principal: str
    project: str
    work_id: str
    runner_id: str
    epoch: int
    generation: int
    deadline_ns: int
    status: str
    result_digest: str


@dataclass
class _Runner:
    principal: str
    project: str
    runner_id: str
    epoch: int
    capabilities: frozenset
    version: str
    limits: Limits
    status: str = "active"


@dataclass
class _Lease:
    grant: LeaseGrant
    runner_key: tuple
    work_key: tuple
    status: str = "issued"
    result_digest: str = ""


class RunnerRegistry:
    """In-memory host registry. Callbacks are trusted local functions.

    verify_receipt(project, runner_id, epoch, lease_id, generation, manifest) -> bool
    verify_teardown(project, runner_id, epoch, lease_id_or_none, proof) -> bool

    Host obligations:
    - Serialize access to this instance; there is no internal locking.
    - Persist runner epochs across process restarts in external storage so
      epochs remain monotonic for a given (project, runner_id).
    - Never transmit transport credentials through callbacks, proofs, or
      the status query; only validation context crosses the boundary.
    """

    def __init__(self, verify_receipt, verify_teardown, *, now=None):
        if not callable(verify_receipt) or not callable(verify_teardown):
            raise Rejected("trusted callback")
        self._verify_receipt = verify_receipt
        self._verify_teardown = verify_teardown
        clock = time.monotonic_ns if now is None else now
        if not callable(clock):
            raise Rejected("clock")
        self._clock = clock
        self._runners = {}
        self._leases = {}
        self._live_by_runner = {}
        self._pending_by_runner = {}
        self._active_work = {}
        self._blocked_work = {}
        self._generation = {}
        self._completed = deque()
        self._sequence = 0
        self._last_now = None

    def _now(self):
        try:
            value = self._clock()
        except Exception as exc:
            raise Rejected("clock") from exc
        if type(value) is not int or value < 0:
            raise Rejected("clock")
        if self._last_now is not None and value < self._last_now:
            raise Rejected("clock rollback")
        self._last_now = value
        return value

    def _trusted(self, callback, *args):
        try:
            result = callback(*args)
        except Exception as exc:
            raise Rejected("trusted callback failed") from exc
        if result is not True:
            raise Rejected("trusted callback rejected")

    def _block(self, work_key, lease_id):
        self._blocked_work.setdefault(work_key, set()).add(lease_id)

    def _release(self, work_key, lease_id):
        blocked = self._blocked_work.get(work_key)
        if blocked is not None:
            blocked.discard(lease_id)
            if not blocked:
                del self._blocked_work[work_key]

    def _drop_live(self, lease):
        live = self._live_by_runner.get(lease.runner_key)
        if live is not None:
            live.discard(lease.grant.lease_id)
            if not live:
                self._live_by_runner.pop(lease.runner_key, None)

    def _add_live(self, lease):
        self._live_by_runner.setdefault(lease.runner_key, set()).add(
            lease.grant.lease_id
        )

    def _add_pending(self, lease):
        self._pending_by_runner.setdefault(lease.runner_key, set()).add(
            lease.grant.lease_id
        )

    def _drop_pending(self, lease):
        pending = self._pending_by_runner.get(lease.runner_key)
        if pending is not None:
            pending.discard(lease.grant.lease_id)
            if not pending:
                self._pending_by_runner.pop(lease.runner_key, None)

    def _record_completed(self, lease_id):
        self._completed.append(lease_id)
        while len(self._completed) > _MAX_COMPLETED_RETENTION:
            old_id = self._completed.popleft()
            old = self._leases.get(old_id)
            if old is not None and old.status in ("finalized", "torn_down"):
                del self._leases[old_id]

    def _revoke_lease(self, lease):
        if lease.status in ("issued", "active"):
            lease.status = "revoked"
            work_key = lease.work_key
            if self._active_work.get(work_key) == lease.grant.lease_id:
                del self._active_work[work_key]
            self._block(work_key, lease.grant.lease_id)
            self._drop_live(lease)
            self._add_pending(lease)

    def _expire_lease(self, lease):
        if lease.status in ("issued", "active"):
            lease.status = "expired"
            work_key = lease.work_key
            if self._active_work.get(work_key) == lease.grant.lease_id:
                del self._active_work[work_key]
            self._block(work_key, lease.grant.lease_id)
            self._drop_live(lease)
            self._add_pending(lease)

    def _context(self, principal, project, runner_id, epoch, lease_id,
                 generation, deadline_ns):
        principal = _principal(principal)
        project = _ident(project, "project")
        runner_id = _ident(runner_id, "runner_id")
        epoch = _range(epoch, "epoch", 1, _MAX_INT)
        lease_id = _hex64(lease_id, "lease_id")
        generation = _range(generation, "generation", 1, _MAX_INT)
        deadline_ns = _range(deadline_ns, "deadline_ns", 1, _MAX_INT)

        lease = self._leases.get(lease_id)
        if lease is None:
            raise Stale("lease_id")
        grant = lease.grant
        if (grant.principal, grant.project, grant.runner_id, grant.epoch,
                grant.generation, grant.deadline_ns) != (
                principal, project, runner_id, epoch, generation, deadline_ns):
            raise Stale("lease identity")

        key = (project, runner_id)
        runner = self._runners.get(key)
        if runner is None or runner.epoch != epoch:
            raise Stale("runner epoch")
        if runner.principal != principal:
            raise Rejected("principal")
        return lease, runner

    def register(self, principal, project, runner_id, epoch, capabilities,
                 version, limits):
        principal = _principal(principal)
        project = _ident(project, "project")
        runner_id = _ident(runner_id, "runner_id")
        epoch = _range(epoch, "epoch", 1, _MAX_INT)
        capabilities = _capabilities(capabilities, "capabilities")
        version = _version(version)
        if type(limits) is not Limits:
            raise Rejected("limits")

        key = (project, runner_id)
        previous = self._runners.get(key)
        if previous is not None:
            if epoch <= previous.epoch:
                raise Stale("epoch")
            if previous.status != "retired":
                raise Conflict("positive teardown proof required")
            if previous.principal != principal:
                raise Rejected("principal")

        self._runners[key] = _Runner(
            principal, project, runner_id, epoch, capabilities, version, limits
        )

    def select(self, principal, project, work_id, runner_id, epoch,
               pinned_version, required, limits, snapshot, ttl_ms):
        principal = _principal(principal)
        project = _ident(project, "project")
        work_id = _ident(work_id, "work_id")
        runner_id = _ident(runner_id, "runner_id")
        epoch = _range(epoch, "epoch", 1, _MAX_INT)
        pinned_version = _version(pinned_version)
        required = _capabilities(required, "required capabilities")
        if type(limits) is not Limits:
            raise Rejected("limits")
        snapshot = _manifest(snapshot, limits.max_files, limits.max_bytes)
        ttl_ms = _range(ttl_ms, "ttl_ms", 1, limits.max_ttl_ms)

        key = (project, runner_id)
        runner = self._runners.get(key)
        if runner is None or runner.epoch != epoch:
            raise Stale("runner epoch")
        if runner.principal != principal:
            raise Rejected("principal")
        if runner.status != "active":
            raise Rejected("runner not active")
        if pinned_version != runner.version:
            raise Rejected("version mismatch")
        if not required.issubset(runner.capabilities):
            raise Rejected("capabilities")
        if (limits.max_files > runner.limits.max_files or
                limits.max_bytes > runner.limits.max_bytes or
                limits.max_ttl_ms > runner.limits.max_ttl_ms or
                limits.max_leases > runner.limits.max_leases):
            raise Rejected("limits")

        now = self._now()
        # Sweep expired issued/active leases for this runner before counting.
        live = self._live_by_runner.get(key)
        if live:
            for lease_id in tuple(live):
                item = self._leases.get(lease_id)
                if item is not None and now >= item.grant.deadline_ns:
                    self._expire_lease(item)
        if live and len(live) >= runner.limits.max_leases:
            raise Rejected("runner lease limit")

        work_key = (project, work_id)
        if self._active_work.get(work_key) is not None:
            raise Conflict("work already active")
        if self._blocked_work.get(work_key):
            raise Conflict("teardown proof required")

        generation = self._generation.get(key, 0) + 1
        if generation >= _MAX_INT:
            raise Rejected("generation")
        self._generation[key] = generation
        self._sequence += 1
        deadline_ns = now + ttl_ms * 1000000
        if deadline_ns > _MAX_INT:
            raise Rejected("deadline")
        material = "\0".join((
            project, work_id, runner_id, str(epoch), str(generation),
            str(deadline_ns), str(self._sequence),
        )).encode("utf-8")
        lease_id = sha256(material).hexdigest()
        if lease_id in self._leases:
            raise Conflict("lease id collision")

        grant = LeaseGrant(
            lease_id, principal, project, work_id, runner_id, epoch,
            generation, deadline_ns, snapshot, limits,
        )
        lease = _Lease(grant, key, work_key)
        self._leases[lease_id] = lease
        self._active_work[work_key] = lease_id
        self._add_live(lease)
        return grant

    def confirm_receipt(self, principal, project, runner_id, epoch, lease_id,
                        generation, deadline_ns, manifest):
        now = self._now()
        lease, runner = self._context(
            principal, project, runner_id, epoch, lease_id, generation, deadline_ns
        )
        if lease.status in ("active", "finalized"):
            raise Conflict("duplicate receipt")
        if lease.status != "issued":
            raise Stale("lease status")
        if runner.status != "active":
            raise Rejected("runner not active")
        if now >= lease.grant.deadline_ns:
            self._expire_lease(lease)
            raise Expired("lease deadline")

        normalized = _manifest(
            manifest,
            lease.grant.limits.max_files,
            lease.grant.limits.max_bytes,
        )
        if normalized != lease.grant.snapshot:
            raise Rejected("snapshot hashes")

        self._trusted(
            self._verify_receipt, project, runner_id, epoch, lease_id,
            generation, normalized,
        )
        # Re-check expiry after the trusted callback returns.
        now = self._now()
        if now >= lease.grant.deadline_ns:
            self._expire_lease(lease)
            raise Expired("lease deadline")
        current = self._runners.get((project, runner_id))
        if (lease.status != "issued" or current is not runner or
                runner.epoch != epoch or runner.status != "active"):
            raise Stale("lease state")
        lease.status = "active"

    def verify_dedicated_claim(self, grant):
        if type(grant) is not LeaseGrant:
            raise Rejected("grant")
        lease, runner = self._context(
            grant.principal, grant.project, grant.runner_id, grant.epoch,
            grant.lease_id, grant.generation, grant.deadline_ns
        )
        if lease.grant != grant:
            raise Stale("lease identity")
        if lease.status != "issued":
            raise Stale("lease status")
        if runner.status != "active":
            raise Rejected("runner not active")
        if (runner.limits.max_leases != 1 or
                lease.grant.limits.max_leases != 1):
            raise Rejected("dedicated lease limit")
        now = self._now()
        if now >= lease.grant.deadline_ns:
            self._expire_lease(lease)
            raise Expired("lease deadline")
        key = lease.runner_key
        if self._live_by_runner.get(key) != {lease.grant.lease_id}:
            raise Conflict("dedicated runner live work")
        if self._pending_by_runner.get(key):
            raise Conflict("dedicated runner pending work")
        if self._active_work.get(lease.work_key) != lease.grant.lease_id:
            raise Conflict("dedicated work")
        return True

    def finalize(self, principal, project, runner_id, epoch, lease_id,
                 generation, deadline_ns, result_digest):
        result_digest = _hex64(result_digest, "result_digest")
        now = self._now()
        lease, runner = self._context(
            principal, project, runner_id, epoch, lease_id, generation, deadline_ns
        )
        if lease.status == "finalized":
            raise Conflict("duplicate finalization")
        if lease.status != "active":
            raise Stale("lease status")
        if runner.status != "active":
            raise Rejected("runner not active")
        if now >= lease.grant.deadline_ns:
            self._expire_lease(lease)
            raise Expired("lease deadline")

        lease.result_digest = result_digest
        lease.status = "finalized"
        work_key = lease.work_key
        if self._active_work.get(work_key) == lease_id:
            del self._active_work[work_key]
        self._drop_live(lease)
        self._record_completed(lease_id)

    def finalize_dedicated(self, principal, project, runner_id, epoch,
                           lease_id, generation, deadline_ns, result_digest,
                           proof):
        result_digest = _hex64(result_digest, "result_digest")
        if type(proof) is not bytes or not 1 <= len(proof) <= 4096:
            raise Rejected("proof")
        now = self._now()
        lease, runner = self._context(
            principal, project, runner_id, epoch, lease_id, generation,
            deadline_ns
        )
        if lease.status == "finalized":
            raise Conflict("duplicate finalization")
        if lease.status != "active":
            raise Stale("lease status")
        if runner.status != "active":
            raise Rejected("runner not active")
        if (runner.limits.max_leases != 1 or
                lease.grant.limits.max_leases != 1):
            raise Rejected("dedicated lease limit")
        if now >= lease.grant.deadline_ns:
            self._expire_lease(lease)
            raise Expired("lease deadline")
        key = lease.runner_key
        if self._live_by_runner.get(key) != {lease_id}:
            raise Conflict("dedicated runner live work")
        if self._pending_by_runner.get(key):
            raise Conflict("dedicated runner pending work")
        if self._active_work.get(lease.work_key) != lease_id:
            raise Conflict("dedicated work")

        self._trusted(
            self._verify_teardown, project, runner_id, epoch, None, proof
        )
        now = self._now()
        if now >= lease.grant.deadline_ns:
            self._expire_lease(lease)
            raise Expired("lease deadline")
        current = self._runners.get(key)
        if (lease.status != "active" or current is not runner or
                runner.epoch != epoch or runner.status != "active"):
            raise Stale("lease state")
        if self._live_by_runner.get(key) != {lease_id}:
            raise Conflict("dedicated runner live work")
        if self._pending_by_runner.get(key):
            raise Conflict("dedicated runner pending work")
        if self._active_work.get(lease.work_key) != lease_id:
            raise Conflict("dedicated work")

        lease.result_digest = result_digest
        lease.status = "finalized"
        if self._active_work.get(lease.work_key) == lease_id:
            del self._active_work[lease.work_key]
        self._drop_live(lease)
        self._record_completed(lease_id)
        runner.status = "retired"
        return True

    def revoke(self, lease_id):
        lease_id = _hex64(lease_id, "lease_id")
        lease = self._leases.get(lease_id)
        if lease is None:
            raise Stale("lease_id")
        if lease.status == "finalized":
            raise Conflict("finalized lease")
        if lease.status in ("revoked", "expired", "torn_down"):
            return
        self._revoke_lease(lease)

    def disconnect(self, principal, project, runner_id, epoch):
        principal = _principal(principal)
        project = _ident(project, "project")
        runner_id = _ident(runner_id, "runner_id")
        epoch = _range(epoch, "epoch", 1, _MAX_INT)
        key = (project, runner_id)
        runner = self._runners.get(key)
        if runner is None or runner.epoch != epoch:
            raise Stale("runner epoch")
        if runner.principal != principal:
            raise Rejected("principal")
        if runner.status == "retired":
            raise Stale("runner retired")
        if runner.status == "quarantined":
            return
        runner.status = "quarantined"
        live = self._live_by_runner.get(key)
        if live:
            for lease_id in tuple(live):
                lease = self._leases.get(lease_id)
                if lease is not None and lease.grant.epoch == epoch:
                    self._revoke_lease(lease)

    def prove_teardown(self, project, runner_id, epoch, lease_id, proof):
        project = _ident(project, "project")
        runner_id = _ident(runner_id, "runner_id")
        epoch = _range(epoch, "epoch", 1, _MAX_INT)
        if lease_id is not None:
            lease_id = _hex64(lease_id, "lease_id")
        if type(proof) is bytes:
            if not 1 <= len(proof) <= 4096:
                raise Rejected("proof")
        elif type(proof) is str:
            if not 1 <= len(proof) <= 4096:
                raise Rejected("proof")
            if any(not 32 <= ord(c) <= 126 for c in proof):
                raise Rejected("proof")
        else:
            raise Rejected("proof")

        key = (project, runner_id)
        runner = self._runners.get(key)
        if runner is None or runner.epoch != epoch:
            raise Stale("runner epoch")

        if lease_id is not None:
            lease = self._leases.get(lease_id)
            if lease is None or lease.runner_key != key or lease.grant.epoch != epoch:
                raise Stale("lease_id")
            if lease.status == "finalized":
                raise Rejected("lease finalized")
            if lease.status == "torn_down":
                return
            self._trusted(
                self._verify_teardown, project, runner_id, epoch, lease_id, proof
            )
            if lease.status in ("issued", "active"):
                self._revoke_lease(lease)
            self._release(lease.work_key, lease.grant.lease_id)
            lease.status = "torn_down"
            self._drop_pending(lease)
            self._record_completed(lease_id)
            return

        if runner.status == "retired":
            return
        self._trusted(
            self._verify_teardown, project, runner_id, epoch, None, proof
        )
        runner.status = "retired"
        lease_ids = set()
        live = self._live_by_runner.get(key)
        if live:
            lease_ids.update(live)
        pending = self._pending_by_runner.get(key)
        if pending:
            lease_ids.update(pending)
        for lid in lease_ids:
            lease = self._leases.get(lid)
            if lease is None or lease.runner_key != key:
                continue
            if lease.grant.epoch != epoch:
                continue
            if lease.status in ("issued", "active"):
                self._revoke_lease(lease)
            if lease.status in ("revoked", "expired"):
                self._release(lease.work_key, lease.grant.lease_id)
                lease.status = "torn_down"
                self._drop_pending(lease)
                self._record_completed(lid)

    def _status_of(self, lease):
        grant = lease.grant
        return LeaseStatus(
            lease_id=grant.lease_id,
            principal=grant.principal,
            project=grant.project,
            work_id=grant.work_id,
            runner_id=grant.runner_id,
            epoch=grant.epoch,
            generation=grant.generation,
            deadline_ns=grant.deadline_ns,
            status=lease.status,
            result_digest=lease.result_digest,
        )

    def status_for(self, lease_id):
        """Return an immutable status for one lease.

        Validate lease_id and raise Rejected when the lease is unknown.
        """
        if type(lease_id) is not str or len(lease_id) != 64:
            raise Rejected("lease_id")
        lease = self._leases.get(lease_id)
        if lease is None:
            raise Rejected("lease_id")
        return self._status_of(lease)

    def status(self):
        """Return an immutable snapshot of every tracked lease.

        Trusted host obligations: serialize access to this registry, persist
        the runner epoch in external storage across restarts so epochs remain
        monotonic, and never pass transport credentials through callbacks or
        through this result. Callers must treat the returned tuple of frozen
        records as read-only and must not retain references into mutable state.
        """
        return tuple(self._status_of(lease) for lease in self._leases.values())

    def confirm_bytes(self, grant, files):
        """Trusted host serializes access. Authenticate grant, validate files, confirm recomputed manifest."""
        if type(grant) is not LeaseGrant:
            raise Rejected("grant")
        if type(files) is not tuple:
            raise Rejected("files")

        lease, runner = self._context(
            grant.principal, grant.project, grant.runner_id, grant.epoch,
            grant.lease_id, grant.generation, grant.deadline_ns
        )
        if lease.grant != grant:
            raise Stale("lease identity")
        if lease.status in ("active", "finalized"):
            raise Conflict("duplicate receipt")
        if lease.status != "issued":
            raise Stale("lease status")
        if runner.status != "active":
            raise Rejected("runner not active")

        now = self._now()
        if now >= lease.grant.deadline_ns:
            self._expire_lease(lease)
            raise Expired("lease deadline")

        limits = lease.grant.limits
        if not 1 <= len(files) <= limits.max_files:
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
        manifest = tuple(
            (path, len(payload), sha256(payload).hexdigest())
            for path, payload in validated
        )
        self.confirm_receipt(
            grant.principal, grant.project, grant.runner_id, grant.epoch,
            grant.lease_id, grant.generation, grant.deadline_ns, manifest
        )
        return None
