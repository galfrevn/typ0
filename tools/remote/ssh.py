from __future__ import annotations

import hashlib
import os
import resource
import selectors
import stat
import subprocess
import time

__all__ = ("verify_snapshot",)

_SSH = "/usr/bin/ssh"
_SUBSYSTEM = "snapshot-digest-v1"
_ENV = {
    "PATH": "/usr/bin:/bin",
    "LANG": "C",
    "LC_ALL": "C",
    "HOME": "/nonexistent",
}
_ALLOWED_USER = frozenset(
    "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_.-"
)
_MAX_OUT = 65
_MAX_ERR = 4096
_MAX_TTL_NS = 24 * 60 * 60 * 1_000_000_000
_SAFE_PATH_CHARS = frozenset(
    "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789/._-"
)


class _Fail(RuntimeError):
    pass


def _now():
    return time.monotonic_ns()


def _costs(before):
    after = resource.getrusage(resource.RUSAGE_CHILDREN)
    user = int((after.ru_utime - before.ru_utime) * 1_000_000_000)
    system = int((after.ru_stime - before.ru_stime) * 1_000_000_000)
    return {
        "cpu_user_ns": user,
        "cpu_system_ns": system,
        "cpu_total_ns": user + system,
    }


def _record_cost(cost, process_costs):
    if cost is None:
        return
    if isinstance(cost, dict):
        if type(cost) is not dict:
            process_costs = dict(process_costs)
        cost.update(process_costs)
        return
    cost(dict(process_costs))


def _host(value):
    if type(value) is not str or not 1 <= len(value) <= 15:
        raise _Fail("host")
    parts = value.split(".")
    if len(parts) != 4:
        raise _Fail("host")
    for part in parts:
        if not part or len(part) > 3 or not all("0" <= c <= "9" for c in part):
            raise _Fail("host")
        if len(part) > 1 and part[0] == "0":
            raise _Fail("host")
        if int(part) > 255:
            raise _Fail("host")
    return value


def _port(value):
    if type(value) is not int or value < 1 or value > 65535:
        raise _Fail("port")
    return value


def _user(value):
    if type(value) is not str or not 1 <= len(value) <= 64:
        raise _Fail("user")
    if value in (".", "..") or value[0] == "-":
        raise _Fail("user")
    if any(c not in _ALLOWED_USER for c in value):
        raise _Fail("user")
    return value


def _check_ancestor(st, name, immediate):
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
        raise _Fail(name)
    mode = stat.S_IMODE(st.st_mode)
    uid = st.st_uid
    if immediate:
        if uid != os.geteuid() or mode != 0o700:
            raise _Fail(name)
        return
    if uid == os.geteuid():
        if mode & 0o077 or not (mode & 0o100):
            raise _Fail(name)
        return
    if uid == 0:
        if mode & stat.S_ISVTX and mode & 0o002:
            return
        if mode & 0o022:
            raise _Fail(name)
        return
    raise _Fail(name)


def _validate_path(path, name):
    if type(path) is not str or not path.startswith("/") or len(path) > 4096:
        raise _Fail(name)
    if path.endswith("/"):
        raise _Fail(name)
    if any(c not in _SAFE_PATH_CHARS for c in path):
        raise _Fail(name)
    comps = path[1:].split("/")
    if not comps or any(
        not comp or comp in (".", "..") or len(comp) > 255 for comp in comps
    ):
        raise _Fail(name)
    try:
        real = os.path.realpath(path)
    except Exception as exc:
        raise _Fail(name) from exc
    if real != path:
        raise _Fail(name)
    try:
        root = os.lstat("/")
    except Exception as exc:
        raise _Fail(name) from exc
    _check_ancestor(root, name, len(comps) == 1)
    acc = "/"
    for index, comp in enumerate(comps[:-1]):
        acc = os.path.join(acc, comp)
        try:
            st = os.lstat(acc)
        except Exception as exc:
            raise _Fail(name) from exc
        _check_ancestor(st, name, index == len(comps) - 2)
    try:
        st = os.lstat(path)
    except Exception as exc:
        raise _Fail(name) from exc
    if not stat.S_ISREG(st.st_mode):
        raise _Fail(name)
    if st.st_uid != os.geteuid():
        raise _Fail(name)
    if stat.S_IMODE(st.st_mode) != 0o600:
        raise _Fail(name)
    if st.st_nlink != 1:
        raise _Fail(name)
    return path


def _endpoint(value):
    if type(value) is not tuple or len(value) != 5:
        raise _Fail("endpoint")
    host, port, user, known_hosts, identity = value
    host = _host(host)
    port = _port(port)
    user = _user(user)
    known_hosts = _validate_path(known_hosts, "known_hosts")
    identity = _validate_path(identity, "identity")
    return host, port, user, known_hosts, identity


def _authorize(host_authorize, grant, host, port, user, known_hosts, identity):
    # Host must bind registered version, _SUBSYSTEM, destination, epoch, paths.
    try:
        result = host_authorize(
            grant, host, port, user, known_hosts, identity, _SUBSYSTEM
        )
    except Exception as exc:
        raise _Fail("authorize") from exc
    if result is not True:
        raise _Fail("authorize")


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
        matches = [
            item for item in statuses
            if getattr(item, "lease_id", None) == lease_id
        ]
        if len(matches) != 1:
            raise _Fail("lease")
        status = matches[0]
    if getattr(status, "lease_id", None) != lease_id:
        raise _Fail("lease")
    keys = (
        "principal", "project", "work_id", "runner_id", "epoch",
        "generation", "deadline_ns",
    )
    if any(
        getattr(status, key, None) != getattr(grant, key, None)
        for key in keys
    ):
        raise _Fail("lease")
    return status


def _check_deadline(deadline):
    now = _now()
    if type(deadline) is not int or deadline <= 0:
        raise _Fail("grant")
    if now >= deadline:
        raise _Fail("deadline")
    if deadline - now > _MAX_TTL_NS:
        raise _Fail("clock")


def _require(registry, grant, wanted, deadline):
    _check_deadline(deadline)
    status = _lease_status(registry, grant)
    _check_deadline(deadline)
    if status.status != wanted:
        raise _Fail("lease state")
    return status


def _args(host, port, user, known_hosts, identity):
    return [
        _SSH,
        "-F", "/dev/null",
        "-o", "BatchMode=yes",
        "-o", "IdentitiesOnly=yes",
        "-o", "IdentityAgent=none",
        "-o", "ClearAllForwardings=yes",
        "-o", "ProxyCommand=none",
        "-o", "ProxyJump=none",
        "-o", "PermitLocalCommand=no",
        "-o", "ForwardAgent=no",
        "-o", "ForwardX11=no",
        "-o", "ForwardX11Trusted=no",
        "-o", "GSSAPIAuthentication=no",
        "-o", "HostbasedAuthentication=no",
        "-o", "PubkeyAuthentication=yes",
        "-o", "PreferredAuthentications=publickey",
        "-o", "ControlMaster=no",
        "-o", "ControlPath=none",
        "-o", "RequestTTY=no",
        "-o", "StrictHostKeyChecking=yes",
        "-o", "UserKnownHostsFile=" + known_hosts,
        "-o", "GlobalKnownHostsFile=/dev/null",
        "-o", "PasswordAuthentication=no",
        "-o", "KbdInteractiveAuthentication=no",
        "-i", identity,
        "-p", str(port),
        "-l", user,
        "-s",
        host,
        _SUBSYSTEM,
    ]


def _close_key(selector, fds, name):
    fd = fds.pop(name, None)
    if fd is not None:
        try:
            selector.unregister(fd)
        except Exception:
            pass


def _wait_checked(
    child, registry, grant, host_authorize, host, port, user, known_hosts,
    identity, deadline
):
    while True:
        _require(registry, grant, "active", deadline)
        _authorize(
            host_authorize, grant, host, port, user, known_hosts, identity
        )
        _check_deadline(deadline)
        if child.poll() is not None:
            return
        remaining = deadline - _now()
        if remaining <= 0:
            raise _Fail("deadline")
        timeout = min(remaining / 1_000_000_000, 0.05)
        try:
            child.wait(timeout=timeout)
            return
        except subprocess.TimeoutExpired:
            continue


def _pump(
    child, payload, registry, grant, host_authorize, host, port, user,
    known_hosts, identity, deadline
):
    selector = selectors.DefaultSelector()
    fds = {}
    try:
        for name, stream, events in (
            ("in", child.stdin, selectors.EVENT_WRITE),
            ("out", child.stdout, selectors.EVENT_READ),
            ("err", child.stderr, selectors.EVENT_READ),
        ):
            fd = stream.fileno()
            os.set_blocking(fd, False)
            selector.register(fd, events, name)
            fds[name] = fd

        written = 0
        out = bytearray()
        err = bytearray()
        in_open = True
        out_open = True
        err_open = True

        if len(payload) == 0:
            _close_key(selector, fds, "in")
            in_open = False
            try:
                child.stdin.close()
            except Exception:
                pass

        while in_open or out_open or err_open:
            _require(registry, grant, "active", deadline)
            _authorize(
                host_authorize, grant, host, port, user, known_hosts, identity
            )
            remaining = deadline - _now()
            if remaining <= 0:
                raise _Fail("deadline")
            timeout = min(remaining / 1_000_000_000, 0.05)
            events = selector.select(timeout)
            if not events:
                continue

            for key, mask in events:
                name = key.data
                fd = key.fd
                if name == "in":
                    if not (mask & selectors.EVENT_WRITE):
                        continue
                    if written >= len(payload):
                        _close_key(selector, fds, "in")
                        in_open = False
                        try:
                            child.stdin.close()
                        except Exception:
                            pass
                        continue
                    _require(registry, grant, "active", deadline)
                    _authorize(
                        host_authorize, grant, host, port, user, known_hosts,
                        identity
                    )
                    _require(registry, grant, "active", deadline)
                    try:
                        count = os.write(
                            fd, payload[written:written + 65536]
                        )
                    except BlockingIOError:
                        continue
                    except OSError:
                        _close_key(selector, fds, "in")
                        in_open = False
                        try:
                            child.stdin.close()
                        except Exception:
                            pass
                        continue
                    written += count
                    if written >= len(payload):
                        _close_key(selector, fds, "in")
                        in_open = False
                        try:
                            child.stdin.close()
                        except Exception:
                            pass
                elif name == "out":
                    try:
                        data = os.read(fd, 4096)
                    except BlockingIOError:
                        continue
                    except OSError:
                        data = b""
                    if data:
                        out.extend(data)
                        if len(out) > _MAX_OUT:
                            raise _Fail("stdout")
                    else:
                        _close_key(selector, fds, "out")
                        out_open = False
                        try:
                            child.stdout.close()
                        except Exception:
                            pass
                else:
                    try:
                        data = os.read(fd, 4096)
                    except BlockingIOError:
                        continue
                    except OSError:
                        data = b""
                    if data:
                        err.extend(data)
                        if len(err) > _MAX_ERR:
                            raise _Fail("stderr")
                    else:
                        _close_key(selector, fds, "err")
                        err_open = False
                        try:
                            child.stderr.close()
                        except Exception:
                            pass

        _require(registry, grant, "active", deadline)
        _authorize(
            host_authorize, grant, host, port, user, known_hosts, identity
        )
        if written != len(payload):
            raise _Fail("stdin")
        _wait_checked(
            child, registry, grant, host_authorize, host, port, user,
            known_hosts, identity, deadline
        )
        return bytes(out), bytes(err)
    finally:
        try:
            selector.close()
        except Exception:
            pass


def _reap(child):
    try:
        if child.poll() is None:
            child.kill()
    except Exception:
        pass
    try:
        child.wait(timeout=1)
    except Exception:
        try:
            child.kill()
        except Exception:
            pass
        try:
            child.wait(timeout=1)
        except Exception:
            pass
    for stream in (child.stdin, child.stdout, child.stderr):
        try:
            if stream is not None:
                stream.close()
        except Exception:
            pass


def _revoke(registry, grant):
    try:
        registry.revoke(grant.lease_id)
    except Exception:
        pass


def verify_snapshot(
    endpoint, registry, grant, snapshot, host_authorize, *, cost=None,
    defer_finalize=False,
):
    started = _now()
    if not callable(host_authorize):
        raise _Fail("authorize")
    if cost is not None and not isinstance(cost, dict) and not callable(cost):
        raise _Fail("cost")
    if type(defer_finalize) is not bool:
        raise _Fail("finalize mode")
    usage_before = resource.getrusage(resource.RUSAGE_CHILDREN)
    process_costs = None
    child = None
    engaged = False
    finalized = False
    deferred_ok = False
    try:
        if type(snapshot) is not bytes:
            raise _Fail("snapshot")
        try:
            deadline = grant.deadline_ns
        except Exception as exc:
            raise _Fail("grant") from exc
        _check_deadline(deadline)
        limits = getattr(grant, "limits", None)
        max_bytes = getattr(limits, "max_bytes", None)
        if type(max_bytes) is not int or max_bytes <= 0:
            raise _Fail("limits")
        if len(snapshot) > max_bytes:
            raise _Fail("snapshot")
        manifest = getattr(grant, "snapshot", None)
        # This subsystem capability is limited to one manifest entry.
        if type(manifest) is not tuple or len(manifest) != 1:
            raise _Fail("snapshot manifest")
        entry = manifest[0]
        if (
            type(entry) is not tuple
            or len(entry) != 3
            or type(entry[0]) is not str
        ):
            raise _Fail("snapshot manifest")
        path = entry[0]
        expected = hashlib.sha256(snapshot).hexdigest()

        host, port, user, known_hosts, identity = _endpoint(endpoint)
        _require(registry, grant, "issued", deadline)
        engaged = True
        _authorize(
            host_authorize, grant, host, port, user, known_hosts, identity
        )
        _require(registry, grant, "issued", deadline)
        try:
            registry.confirm_bytes(grant, ((path, snapshot),))
        except Exception as exc:
            raise _Fail("confirm") from exc
        _require(registry, grant, "active", deadline)
        _authorize(
            host_authorize, grant, host, port, user, known_hosts, identity
        )
        _validate_path(known_hosts, "known_hosts")
        _validate_path(identity, "identity")

        args = _args(host, port, user, known_hosts, identity)
        _require(registry, grant, "active", deadline)
        try:
            child = subprocess.Popen(
                args,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=_ENV,
                shell=False,
                close_fds=True,
                bufsize=0,
            )
        except OSError as exc:
            raise _Fail("ssh unavailable") from exc

        _require(registry, grant, "active", deadline)
        _authorize(
            host_authorize, grant, host, port, user, known_hosts, identity
        )
        _validate_path(known_hosts, "known_hosts")
        _validate_path(identity, "identity")

        out, err = _pump(
            child, snapshot, registry, grant, host_authorize, host, port,
            user, known_hosts, identity, deadline
        )
        _require(registry, grant, "active", deadline)
        _authorize(
            host_authorize, grant, host, port, user, known_hosts, identity
        )
        if child.returncode != 0:
            raise _Fail("ssh rc")
        if err:
            raise _Fail("stderr")
        if out != (expected + "\n").encode("ascii"):
            raise _Fail("digest")

        if defer_finalize:
            _require(registry, grant, "active", deadline)
            process_costs = _costs(usage_before)
            result = {
                "digest": expected,
                "wall_ns": _now() - started,
                "process_costs": process_costs,
            }
            deferred_ok = True
            return result

        _require(registry, grant, "active", deadline)
        try:
            registry.finalize(
                grant.principal, grant.project, grant.runner_id, grant.epoch,
                grant.lease_id, grant.generation, grant.deadline_ns, expected
            )
        except Exception as exc:
            raise _Fail("finalize") from exc
        finalized = True

        process_costs = _costs(usage_before)
        return {
            "digest": expected,
            "wall_ns": _now() - started,
            "process_costs": process_costs,
        }
    finally:
        if child is not None:
            _reap(child)
        if engaged and not finalized and not deferred_ok:
            _revoke(registry, grant)
        try:
            if process_costs is None:
                process_costs = _costs(usage_before)
            _record_cost(cost, process_costs)
            if deferred_ok:
                _require(registry, grant, "active", deadline)
        except BaseException:
            if deferred_ok and engaged and not finalized:
                try:
                    _revoke(registry, grant)
                except BaseException:
                    pass
            raise
