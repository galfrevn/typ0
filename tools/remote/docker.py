"""Lifecycle: trusted host supplies approved local exact ID; validate inputs; require issued; check local server and image; confirm_bytes; create capped container with no logs; inspect exact identity and image config; start -ai with stdin; verify digest, state, active and deadline; reconcile uncertain create; remove by exact ID; prove absent; return evidence; never finalize or retire runner. CPU limits exclude daemon."""
from __future__ import annotations

import hashlib
import json
import resource
import secrets
import subprocess
import time

__all__ = ("verify_snapshot", "confirm_snapshot", "retire_snapshot")

_DOCKER = "/usr/local/bin/docker"
_HOST = "unix:///var/run/docker.sock"
_ENV = {
    "PATH": "/usr/local/bin:/usr/bin:/bin",
    "LANG": "C",
    "LC_ALL": "C",
    "HOME": "/nonexistent",
    "DOCKER_CONFIG": "/nonexistent",
}
_LABEL = "local.verify.owner"
_SERVER = "28.3.3"
_HEX = "0123456789abcdef"
_CLEANUP_NS = 5_000_000_000


class _Fail(RuntimeError):
    pass


def _now():
    return time.monotonic_ns()


def _pinned(value):
    return (
        type(value) is str
        and value.startswith("sha256:")
        and len(value) == 71
        and all(c in _HEX for c in value[7:])
    )


def _timeout(deadline, cap=None):
    remaining = deadline - _now()
    if remaining <= 0:
        raise _Fail("deadline")
    if cap is not None:
        remaining = min(remaining, int(cap * 1_000_000_000))
    return max(remaining / 1_000_000_000, 1e-6)


def _run(args, deadline, *, data=None, cap=None):
    try:
        return subprocess.run(
            [_DOCKER, "--host", _HOST] + args,
            input=data,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=_timeout(deadline, cap),
            env=_ENV,
            shell=False,
            check=False,
        )
    except OSError as exc:
        raise _Fail("docker unavailable") from exc


def _ok(args, deadline, *, data=None, cap=None):
    try:
        proc = _run(args, deadline, data=data, cap=cap)
    except subprocess.TimeoutExpired as exc:
        raise _Fail("docker timeout") from exc
    if proc.returncode != 0:
        raise _Fail("docker command failed")
    return proc


def _not_found(ref, stderr, returncode):
    if returncode != 1:
        return False
    try:
        text = stderr.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return text == "Error response from daemon: No such container: " + ref + "\n"


def _inspect(ref, deadline, retries=4):
    for _ in range(retries):
        try:
            proc = _run(
                ["container", "inspect", "--format", "{{json .}}", ref],
                deadline,
                cap=0.5,
            )
        except subprocess.TimeoutExpired:
            proc = None
        if proc is not None:
            if proc.returncode == 0:
                try:
                    return json.loads(proc.stdout.decode("utf-8"))
                except Exception as exc:
                    raise _Fail("inspect parse") from exc
            if _not_found(ref, proc.stderr, proc.returncode):
                return None
        if _now() >= deadline:
            break
        time.sleep(0.01)
    raise _Fail("inspect unavailable")


def _verify_obj(obj, cid, name, owner):
    if not isinstance(obj, dict):
        raise _Fail("identity")
    if obj.get("Id") != cid or obj.get("Name") != "/" + name:
        raise _Fail("identity")
    labels = ((obj.get("Config") or {}).get("Labels") or {})
    if labels.get(_LABEL) != owner:
        raise _Fail("ownership")


def _verify_created(obj, cid, name, owner, image_id, *, retiring=False):
    _verify_obj(obj, cid, name, owner)
    if obj.get("Image") != image_id:
        raise _Fail("image")
    config = obj.get("Config") or {}
    if config.get("Entrypoint") != ["/bin/busybox"]:
        raise _Fail("entrypoint")
    if config.get("Cmd") != ["sha256sum"]:
        raise _Fail("cmd")
    if config.get("User") != "65534:65534":
        raise _Fail("user")
    host = obj.get("HostConfig") or {}
    if host.get("NetworkMode") != "none":
        raise _Fail("network")
    if host.get("ReadonlyRootfs") is not True:
        raise _Fail("readonly")
    if host.get("Privileged") is not False:
        raise _Fail("privileged")
    if obj.get("Mounts") != []:
        raise _Fail("mounts")
    if host.get("CapDrop") != ["ALL"]:
        raise _Fail("capdrop")
    if host.get("CapAdd") not in (None, []):
        raise _Fail("capadd")
    pids = host.get("PidsLimit")
    if type(pids) is not int or (pids != 1 and not (retiring and pids == 64)):
        raise _Fail("pids")
    memory = host.get("Memory")
    memory_swap = host.get("MemorySwap")
    expected = 8 * 1024 * 1024 if pids == 1 else 64 * 1024 * 1024
    if type(memory) is not int or memory != expected:
        raise _Fail("memory")
    if type(memory_swap) is not int or memory_swap != expected:
        raise _Fail("memory swap")
    if host.get("NanoCpus") != 500_000_000:
        raise _Fail("cpu")
    if host.get("SecurityOpt") not in (["no-new-privileges:true"], ["no-new-privileges"]):
        raise _Fail("security")
    log = host.get("LogConfig") or {}
    if not isinstance(log, dict) or log.get("Type") != "none" or log.get("Config") not in (None, {}):
        raise _Fail("logs")


def _by_name(name, owner, deadline):
    obj = _inspect(name, deadline)
    if obj is None:
        return None
    cid = obj.get("Id")
    if type(cid) is not str or len(cid) != 64 or any(c not in _HEX for c in cid):
        raise _Fail("unknown")
    if obj.get("Name") != "/" + name:
        raise _Fail("unknown")
    labels = ((obj.get("Config") or {}).get("Labels") or {})
    if labels.get(_LABEL) != owner:
        raise _Fail("unknown")
    return cid


def _reconcile(name, owner):
    deadline = _now() + _CLEANUP_NS
    while True:
        try:
            found = _by_name(name, owner, deadline)
        except _Fail as exc:
            if str(exc) == "unknown":
                raise
            if _now() >= deadline:
                raise _Fail("reconcile") from exc
        else:
            if found is not None:
                return found
            if _now() >= deadline:
                return None
        time.sleep(0.02)


def _cleanup(cid, name, owner):
    deadline = _now() + _CLEANUP_NS
    evidence = {
        "container_id": cid,
        "name": name,
        "owner": owner,
        "absent": True,
        "verified": True,
    }
    for _ in range(3):
        obj = _inspect(cid, deadline, retries=5)
        if obj is None:
            return evidence
        _verify_obj(obj, cid, name, owner)
        try:
            proc = _run(["container", "rm", "-f", cid], deadline, cap=2)
        except subprocess.TimeoutExpired:
            continue
        if proc.returncode == 0:
            continue
    obj = _inspect(cid, deadline, retries=5)
    if obj is None:
        return evidence
    raise _Fail("cleanup unproven")


def _lease_status(registry, grant):
    lease_id = getattr(grant, "lease_id", None)
    status_for = getattr(registry, "status_for", None)
    if status_for is not None:
        try:
            status = status_for(lease_id)
        except Exception as exc:
            raise _Fail("status") from exc
    else:
        try:
            statuses = registry.status()
        except Exception as exc:
            raise _Fail("status") from exc
        matches = [item for item in statuses if getattr(item, "lease_id", None) == lease_id]
        if len(matches) != 1:
            raise _Fail("lease")
        status = matches[0]
    if getattr(status, "lease_id", None) != lease_id:
        raise _Fail("lease")
    keys = ("principal", "project", "runner_id", "epoch", "generation", "work_id", "deadline_ns")
    if any(getattr(status, key, None) != getattr(grant, key, None) for key in keys):
        raise _Fail("lease")
    return status


def _require(registry, grant, wanted, deadline):
    if _now() >= deadline:
        raise _Fail("deadline")
    status = _lease_status(registry, grant)
    if _now() >= deadline:
        raise _Fail("deadline")
    if status.status != wanted:
        raise _Fail("lease state")
    return status


def _record_cost(cost, process_costs):
    if cost is None:
        return
    if isinstance(cost, dict):
        if type(cost) is not dict:
            process_costs = dict(process_costs)
        cost.update(process_costs)
        return
    cost(dict(process_costs))


def _costs(before):
    after = resource.getrusage(resource.RUSAGE_CHILDREN)
    user = int((after.ru_utime - before.ru_utime) * 1_000_000_000)
    system = int((after.ru_stime - before.ru_stime) * 1_000_000_000)
    return {
        "cpu_user_ns": user,
        "cpu_system_ns": system,
        "cpu_total_ns": user + system,
    }


def verify_snapshot(image_id, registry, grant, snapshot, *, cost=None, journal=None):
    started = _now()
    if cost is not None and not isinstance(cost, dict) and not callable(cost):
        raise _Fail("cost")
    if journal is not None:
        if not callable(journal):
            raise _Fail("journal")
        from .runners import LeaseGrant
        if type(grant) is not LeaseGrant:
            raise _Fail("grant")
    usage_before = resource.getrusage(resource.RUSAGE_CHILDREN)
    process_costs = None
    try:
        if not _pinned(image_id):
            raise _Fail("image")
        if type(snapshot) is not bytes:
            raise _Fail("snapshot")
        try:
            deadline = grant.deadline_ns
        except Exception as exc:
            raise _Fail("grant") from exc
        if type(deadline) is not int or deadline <= 0:
            raise _Fail("grant")
        manifest = getattr(grant, "snapshot", None)
        if type(manifest) is not tuple or len(manifest) != 1:
            raise _Fail("snapshot manifest")
        entry = manifest[0]
        if type(entry) is not tuple or len(entry) != 3 or type(entry[0]) is not str:
            raise _Fail("snapshot manifest")
        path = entry[0]
        expected = hashlib.sha256(snapshot).hexdigest()

        _require(registry, grant, "issued", deadline)
        proc = _ok(["version", "--format", "{{.Server.Version}}"], deadline, cap=2)
        if proc.stdout.decode("utf-8", "replace").strip() != _SERVER:
            raise _Fail("server version")
        proc = _ok(["image", "inspect", image_id], deadline, cap=2)
        try:
            images = json.loads(proc.stdout.decode("utf-8"))
        except Exception as exc:
            raise _Fail("image") from exc
        if not isinstance(images, list) or len(images) != 1 or not isinstance(images[0], dict):
            raise _Fail("image")
        image = images[0]
        if image.get("Id") != image_id:
            raise _Fail("image")
        volumes = (image.get("Config") or {}).get("Volumes")
        if volumes not in (None, {}):
            raise _Fail("image volumes")
        _require(registry, grant, "issued", deadline)
        try:
            registry.confirm_bytes(grant, ((path, snapshot),))
        except Exception as exc:
            raise _Fail("confirm") from exc
        _require(registry, grant, "active", deadline)

        owner = secrets.token_hex(16)
        name = "verify-" + owner
        cid = None
        child = None
        try:
            if journal is not None:
                if journal("intent", grant, image_id, name, owner, None) is not True:
                    raise _Fail("journal")
            _require(registry, grant, "active", deadline)
            create_args = [
                "create",
                "--interactive",
                "--name", name,
                "--label", _LABEL + "=" + owner,
                "--log-driver=none",
                "--network", "none",
                "--read-only",
                "--user", "65534:65534",
                "--cap-drop", "ALL",
                "--security-opt", "no-new-privileges",
                "--pids-limit", "1",
                "--memory", "8m",
                "--memory-swap", "8m",
                "--cpus", "0.5",
                "--pull", "never",
                "--entrypoint", "/bin/busybox",
                image_id,
                "sha256sum",
            ]
            try:
                created = _run(create_args, deadline)
            except subprocess.TimeoutExpired as exc:
                found = _reconcile(name, owner)
                if found is not None:
                    _cleanup(found, name, owner)
                raise _Fail("create timeout") from exc
            if created.returncode == 0:
                cid = created.stdout.decode("ascii", "replace").strip()
                if len(cid) != 64 or any(c not in _HEX for c in cid):
                    cid = _reconcile(name, owner)
            else:
                found = _reconcile(name, owner)
                if found is not None:
                    _cleanup(found, name, owner)
                raise _Fail("create")
            if cid is None:
                raise _Fail("create lost")

            obj = _inspect(cid, deadline)
            if obj is None:
                raise _Fail("created absent")
            _verify_created(obj, cid, name, owner, image_id)
            if journal is not None:
                if journal("created", grant, image_id, name, owner, cid) is not True:
                    raise _Fail("journal")
            _require(registry, grant, "active", deadline)
            obj = _inspect(cid, deadline)
            if obj is None:
                raise _Fail("start inspect")
            _verify_created(obj, cid, name, owner, image_id)
            _require(registry, grant, "active", deadline)

            child = subprocess.Popen(
                [_DOCKER, "--host", _HOST, "start", "-ai", cid],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=_ENV,
                shell=False,
            )
            first = True
            out = b""
            err = b""
            while True:
                _require(registry, grant, "active", deadline)
                timeout = _timeout(deadline, 0.05)
                try:
                    if first:
                        out, err = child.communicate(input=snapshot, timeout=timeout)
                        first = False
                    else:
                        out, err = child.communicate(timeout=timeout)
                    break
                except subprocess.TimeoutExpired:
                    first = False
            if child.returncode != 0:
                raise _Fail("start rc")
            _require(registry, grant, "active", deadline)

            obj = _inspect(cid, deadline)
            if obj is None:
                raise _Fail("post inspect")
            _verify_obj(obj, cid, name, owner)
            state = obj.get("State") or {}
            if (
                state.get("Status") != "exited"
                or state.get("Running") is not False
                or state.get("ExitCode") != 0
                or state.get("OOMKilled") is True
            ):
                raise _Fail("container state")
            if err:
                raise _Fail("stderr")
            parts = out.decode("ascii", "replace").strip().split()
            if len(parts) != 2 or parts[0] != expected or parts[1] != "-":
                raise _Fail("digest")
        except BaseException:
            if child is not None:
                try:
                    child.kill()
                except Exception:
                    pass
                try:
                    child.communicate(timeout=1)
                except Exception:
                    pass
            if cid is not None:
                try:
                    _cleanup(cid, name, owner)
                except Exception as exc:
                    raise _Fail("cleanup") from exc
            raise

        teardown = _cleanup(cid, name, owner)
        process_costs = _costs(usage_before)
        result = {
            "digest": expected,
            "wall_ns": _now() - started,
            "process_costs": process_costs,
            "teardown": teardown,
        }
    finally:
        if process_costs is None:
            process_costs = _costs(usage_before)
        _record_cost(cost, process_costs)
    _require(registry, grant, "active", deadline)
    return result


def _snapshot_target(image_id, name, owner, cid):
    if not _pinned(image_id):
        raise _Fail("image")
    if type(owner) is not str or len(owner) != 32 or any(c not in _HEX for c in owner):
        raise _Fail("owner")
    if type(name) is not str or name != "verify-" + owner:
        raise _Fail("name")
    if type(cid) is not str or len(cid) != 64 or any(c not in _HEX for c in cid):
        raise _Fail("container id")


def _require_server(deadline):
    proc = _ok(["version", "--format", "{{.Server.Version}}"], deadline, cap=2)
    if proc.stdout.decode("utf-8", "replace").strip() != _SERVER:
        raise _Fail("server version")


def _inactive_snapshot(image_id, name, owner, cid, deadline):
    obj = _inspect(cid, deadline)
    if obj is None:
        return None
    _verify_created(obj, cid, name, owner, image_id, retiring=True)
    config = obj.get("Config") or {}
    if config.get("Image") != image_id:
        raise _Fail("image")
    if config.get("OpenStdin") is not True:
        raise _Fail("interactive")
    state = obj.get("State") or {}
    if (
        state.get("Status") not in ("created", "exited")
        or state.get("Running") is not False
    ):
        raise _Fail("state")
    return obj


def confirm_snapshot(image_id, name, owner, cid):
    """Confirm one exact created verifier container without mutation."""
    _snapshot_target(image_id, name, owner, cid)
    deadline = _now() + _CLEANUP_NS
    _require_server(deadline)
    obj = _inactive_snapshot(image_id, name, owner, cid, deadline)
    if obj is None:
        raise _Fail("absent")
    if (obj.get("State") or {}).get("Status") != "created":
        raise _Fail("state")
    return True


def retire_snapshot(image_id, name, owner, cid):
    """Retire one trusted inactive verifier container by exact id, proving absence."""
    _snapshot_target(image_id, name, owner, cid)
    deadline = _now() + _CLEANUP_NS
    _require_server(deadline)
    if _inactive_snapshot(image_id, name, owner, cid, deadline) is not None:
        _cleanup(cid, name, owner)
    deadline = _now() + _CLEANUP_NS
    if _by_name(name, owner, deadline) is not None:
        raise _Fail("cleanup unproven")
    if _inspect(cid, deadline, retries=2) is not None:
        raise _Fail("cleanup unproven")
    return {
        "container_id": cid,
        "name": name,
        "owner": owner,
        "absent": True,
        "verified": True,
    }
