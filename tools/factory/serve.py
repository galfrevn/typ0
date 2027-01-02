"""Foreground loopback console for a pre-provisioned Service.

Setup:
  Provision Service state and a coordinator credential with the trusted
  Service API before running this tool. The config must be an absolute path
  to a user-owned single-link regular 0600 JSON file under a 0700 parent
  outside the project. Keys: root, tenant, project, quota_microusd,
  coordinator_token, and optional port, learning_cwd, and library_store.
  library_store is an absolute path to an existing user-owned single-link
  regular 0600 SQLite file outside the project. When set, the console
  receives an opt-in admin revoke callback that creates a per-operation
  LocalSyncStore and live rechecks admin credentials. learning_cwd is a
  canonical absolute path to an existing private local route with memory and
  the fixed Service project. When set, the console receives an opt-in memory
  callback. It requires a live credential for the exact private route actor
  and fixed tenant/project, project liveness via Service.queue, admin for
  mutations and noncoordinator for reads. cwd is never accepted from HTTP.
  Otherwise the callback is disabled. No token belongs in arguments.

  inspection is an optional object with keys actor, cwd, dev, ino, and
  reviews. When set, the console receives an opt-in diff callback gated by
  a distinct web-diff scoped observe grant, not the terminal diff grant.

  Trusted Python hosts may call main with the separate bind_execution
  keyword. bind_execution is a trusted host callable supplied in Python,
  never through CLI, config, JSON, or HTTP. With it, ExecutionService is
  enabled for answer dispatch. Plain CLI has no answer capability.
  Ambiguous decision errors stop processing for host resolution.

Usage:
  python -I -B tools/factory/serve.py --config /absolute/private/config.json
"""

import sys

if not sys.flags.isolated or not sys.dont_write_bytecode:
    raise SystemExit("isolated flags required")

import argparse
import json
import os
import signal
import stat
import threading

_HERE = os.path.dirname(os.path.abspath(__file__))
_TOOLS = os.path.dirname(_HERE)
_ROOT = os.path.dirname(_TOOLS)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from tools.factory import protocol, web
from tools.factory.service import Service
from tools.factory.team import Denied

class _SerializedMixin:
    """Serialize process and request within this process."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._local_lock = threading.Lock()

    def request(self, credential, tenant, project, line):
        with self._local_lock:
            return super().request(credential, tenant, project, line)

    def process(self, credential, tenant, project, limit=64):
        with self._local_lock:
            return super().process(credential, tenant, project, limit)


class _SerializedService(_SerializedMixin, Service):
    pass


def _open_service(root, bind_execution=None):
    if bind_execution is None:
        return _SerializedService(root)
    from tools.factory.host import ExecutionService

    class _SerializedExecutionService(_SerializedMixin, ExecutionService):
        pass

    return _SerializedExecutionService(root, bind=bind_execution)

_MAX_CONFIG = 16384
_PROCESS_LIMIT = 64
_IDLE_INTERVAL = 1.0
_BUSY_INTERVAL = 0.05
_LOOPBACK = "127.0.0.1"


def _fail(message="invalid"):
    raise SystemExit(message)


def _reject_constant(_value):
    raise ValueError


def _unique_pairs(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise ValueError
        out[key] = value
    return out


def _outside_project(path):
    project = os.path.realpath(_ROOT)
    real = os.path.realpath(path)
    return real != project and not real.startswith(project + os.sep)


def _validate_parent(path):
    parent = os.path.dirname(path)
    try:
        st = os.lstat(parent)
    except OSError:
        _fail("invalid config parent")
    if not stat.S_ISDIR(st.st_mode):
        _fail("invalid config parent")
    if st.st_uid != os.geteuid():
        _fail("invalid config parent")
    if (st.st_mode & 0o777) != 0o700:
        _fail("invalid config parent")


def _validate_learning_cwd(path):
    if type(path) is not str or not path:
        _fail("invalid learning cwd")
    if not os.path.isabs(path) or path.startswith("//"):
        _fail("invalid learning cwd")
    try:
        if os.path.normpath(path) != path or os.path.realpath(path) != path:
            _fail("invalid learning cwd")
        st = os.lstat(path)
    except OSError:
        _fail("invalid learning cwd")
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.geteuid():
        _fail("invalid learning cwd")


def _validate_library_store(path):
    if type(path) is not str or not path:
        _fail("invalid library store")
    if path.startswith("//"):
        _fail("invalid library store")
    try:
        from tools.learning.sync_store import _validate_path
    except Exception:
        _fail("invalid library store")
    try:
        _validate_path(path)
    except ValueError:
        _fail("invalid library store")
    if not _outside_project(path):
        _fail("invalid library store")
    _validate_parent(path)


def _read_config(path):
    if not os.path.isabs(path):
        _fail("config path must be absolute")
    _validate_parent(path)
    if not _outside_project(path):
        _fail("config must be outside project")
    try:
        st = os.lstat(path)
    except OSError:
        _fail("invalid config file")
    if not stat.S_ISREG(st.st_mode):
        _fail("invalid config file")
    if st.st_uid != os.geteuid() or st.st_nlink != 1:
        _fail("invalid config file")
    if (st.st_mode & 0o777) != 0o600:
        _fail("invalid config file")
    if st.st_size > _MAX_CONFIG:
        _fail("config too large")
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        _fail("invalid config file")
    try:
        fst = os.fstat(fd)
        if not stat.S_ISREG(fst.st_mode):
            _fail("invalid config file")
        if fst.st_uid != os.geteuid() or fst.st_nlink != 1:
            _fail("invalid config file")
        if (fst.st_mode & 0o777) != 0o600:
            _fail("invalid config file")
        if fst.st_size > _MAX_CONFIG:
            _fail("config too large")
        chunks = []
        remaining = _MAX_CONFIG + 1
        while remaining > 0:
            chunk = os.read(fd, remaining)
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        raw = b"".join(chunks)
    finally:
        os.close(fd)
    if len(raw) > _MAX_CONFIG:
        _fail("config too large")
    try:
        data = json.loads(
            raw.decode("utf-8"),
            object_pairs_hook=_unique_pairs,
            parse_constant=_reject_constant,
        )
    except (UnicodeError, json.JSONDecodeError, ValueError, RecursionError):
        _fail("invalid config json")
    if type(data) is not dict:
        _fail("invalid config")
    required = {
        "root",
        "tenant",
        "project",
        "quota_microusd",
        "coordinator_token",
    }
    allowed = required | {"port", "learning_cwd", "library_store", "inspection"}
    keys = set(data.keys())
    if not (required <= keys <= allowed):
        _fail("invalid config keys")
    for key in ("root", "tenant", "project", "coordinator_token"):
        if type(data[key]) is not str or not data[key]:
            _fail("invalid config value")
    if not os.path.isabs(data["root"]):
        _fail("root must be absolute")
    quota = data["quota_microusd"]
    if type(quota) is not int or quota < 0:
        _fail("invalid quota")
    token = data["coordinator_token"]
    if len(token.encode("utf-8")) > 4096:
        _fail("invalid token")
    if "port" in data:
        port = data["port"]
        if type(port) is not int or port < 0 or port > 65535 or port == 80:
            _fail("invalid port")
    if "learning_cwd" in data:
        _validate_learning_cwd(data["learning_cwd"])
    if "library_store" in data:
        _validate_library_store(data["library_store"])
    return data


def _require_existing_state(root, tenant, project):
    try:
        st = os.lstat(root)
    except OSError:
        _fail("missing service state")
    if not stat.S_ISDIR(st.st_mode):
        _fail("missing service state")
    authority = os.path.join(root, "authority.sqlite")
    try:
        st = os.lstat(authority)
    except OSError:
        _fail("missing service state")
    if not stat.S_ISREG(st.st_mode):
        _fail("missing service state")
    tenant_hex = tenant.encode("utf-8").hex()
    project_hex = project.encode("utf-8").hex()
    queue = os.path.join(root, tenant_hex, project_hex, "queue.sqlite")
    try:
        st = os.lstat(queue)
    except OSError:
        _fail("missing service state")
    if not stat.S_ISREG(st.st_mode):
        _fail("missing service state")


def _require_console():
    path = os.path.join(_HERE, "console.html")
    try:
        st = os.lstat(path)
    except OSError:
        _fail("missing console")
    if not stat.S_ISREG(st.st_mode):
        _fail("missing console")
    return path


def _make_learning(service, tenant, project, cwd):
    from tools.alpha.local import (
        _load_config, _match_route, _resolve_component, _require_unchanged,
    )

    try:
        config, digest = _load_config()
        route = _match_route(config, cwd, False)
        if (route is None or "memory" not in route["components"] or
                route["project"] != project):
            raise ValueError
    except Exception:
        raise ValueError("invalid learning")
    bound_actor = route["actor"]

    def learning(credential, request_tenant, request_project, actor, command):
        try:
            with service._local_lock:
                if request_tenant != tenant or request_project != project:
                    raise Denied("denied")
                if actor != bound_actor:
                    raise Denied("denied")
                service.queue(credential, tenant, project, 0, 1)
                auth_actor, role = service._api._authenticate_request(
                    credential, tenant, project
                )
                if auth_actor != bound_actor:
                    raise Denied("denied")
                op = command.split(" ", 1)[0]
                if op in ("status", "list"):
                    if role == "coordinator":
                        raise Denied("denied")
                elif role != "admin":
                    raise Denied("denied")
                config, digest = _load_config()
                route = _match_route(config, cwd, False)
                if (route is None or route["actor"] != bound_actor or
                        route["project"] != project or
                        "memory" not in route["components"]):
                    raise Denied("denied")
                def live():
                    try:
                        live_actor, live_role = (
                            service._api._authenticate_request(
                                credential, tenant, project
                            )
                        )
                        return (live_actor == bound_actor and
                                live_role == role)
                    except Exception:
                        return False
                read_until = []
                handler = _resolve_component(
                    config, digest, "memory", cwd, live=live,
                    read_until=read_until,
                )
                text = handler(command)
                if text == "Denied.":
                    raise Denied("denied")
                if op in ("status", "list"):
                    service.queue(credential, tenant, project, 0, 1)
                    _require_unchanged(route, digest)
                    if not live():
                        raise Denied("denied")
                    if len(read_until) != 1 or not read_until[0]():
                        raise Denied("denied")
                return text
        except Denied:
            raise
        except Exception:
            raise Denied("denied") from None

    return learning


def _make_diff(service, data, path):
    from tools.alpha import inspection, terminal

    if type(data) is not dict or "inspection" not in data:
        raise ValueError("invalid inspection")
    ins = data["inspection"]
    if type(ins) is not dict or set(ins) != {
        "actor", "cwd", "dev", "ino", "reviews"
    }:
        raise ValueError("invalid inspection")
    actor = ins["actor"]
    cwd = ins["cwd"]
    dev = ins["dev"]
    ino = ins["ino"]
    if not protocol._id(actor):
        raise ValueError("invalid inspection")
    if type(cwd) is not str or not cwd:
        raise ValueError("invalid inspection")
    if type(dev) is not int or type(ino) is not int:
        raise ValueError("invalid inspection")
    _validate_learning_cwd(cwd)
    try:
        st = os.stat(cwd)
    except OSError:
        raise ValueError("invalid inspection") from None
    if st.st_dev != dev or st.st_ino != ino or st.st_uid != os.getuid():
        raise ValueError("invalid inspection")
    try:
        safe = terminal._ancestors_safe([path, data["root"]], {(dev, ino)})
        for p in (path, data["root"]):
            if os.path.commonpath([cwd, p]) in (cwd, p):
                safe = False
                break
    except Exception:
        safe = False
    if not safe:
        raise ValueError("invalid inspection")
    cfg = dict(
        ins,
        tenant=data["tenant"],
        project=data["project"],
        service_root=data["root"],
    )
    inspection.validate(cfg)

    tenant = data["tenant"]
    project = data["project"]

    def diff(credential, req_tenant, req_project, req_actor,
             approval, index, offset, artifact):
        try:
            if req_tenant != tenant or req_project != project or req_actor != actor:
                raise Denied("denied")

            def authorize():
                current = _read_config(path)
                if json.dumps(current, sort_keys=True) != json.dumps(data, sort_keys=True):
                    raise Denied("denied")
                with service._local_lock:
                    auth_actor, role = service._api._authenticate_request(
                        credential, tenant, project
                    )
                    if auth_actor != req_actor or role not in ("reader", "operator"):
                        raise Denied("denied")
                service.queue(credential, tenant, project, 0, 1)
                return role

            return inspection.read(
                cfg,
                authorize,
                approval,
                index,
                offset,
                artifact,
                web=True,
            )
        except (Exception, SystemExit):
            raise Denied("denied") from None

    return diff


def _make_library(service, tenant, project, store_path):
    try:
        from tools.learning.sync_store import LocalSyncStore
    except Exception:
        raise ValueError("invalid library store")

    def library(credential, request_tenant, request_project, actor,
                digest, expected_revision):
        with service._local_lock:
            if request_tenant != tenant or request_project != project:
                raise Denied("denied")
            try:
                auth_actor, role = service._api._authenticate_request(
                    credential, tenant, project
                )
            except Exception:
                raise Denied("denied") from None
            if auth_actor != actor or role != "admin":
                raise Denied("denied")
            try:
                service.queue(credential, tenant, project, 0, 1)
            except Exception:
                raise Denied("denied") from None

            def authorize(t, p, d, action):
                if t != tenant or p != project or d != digest:
                    return False
                if action != "revoke":
                    return False
                try:
                    a_actor, a_role = service._api._authenticate_request(
                        credential, tenant, project
                    )
                except Exception:
                    return False
                if a_actor != actor or a_role != "admin":
                    return False
                try:
                    service.queue(credential, tenant, project, 0, 1)
                except Exception:
                    return False
                return True

            try:
                store = LocalSyncStore(store_path, authorize=authorize)
            except Exception:
                raise Denied("denied") from None
            try:
                result = store.web_admin_revoke(
                    tenant, project, digest, expected_revision
                )
            except PermissionError:
                raise Denied("denied") from None
            except protocol.ProtocolError:
                raise
            except Exception:
                raise Denied("denied") from None
            finally:
                try:
                    store.close()
                except Exception:
                    pass
            if result is True:
                return True
            raise protocol.ProtocolError("conflict")

    return library


def _serve(server, stop, failed):
    try:
        server.serve_forever(poll_interval=0.2)
    except Exception:
        failed.set()
        stop.set()


def _run(server, service, token, tenant, project):
    stop = threading.Event()
    failed = threading.Event()
    reason = [None]

    def _signal(_signum, _frame):
        stop.set()

    signal.signal(signal.SIGTERM, _signal)
    signal.signal(signal.SIGINT, _signal)

    thread = threading.Thread(
        target=_serve,
        args=(server, stop, failed),
        daemon=False,
    )
    thread.start()
    host, bound_port = server.server_address[0], server.server_address[1]
    print("Listening on http://%s:%d" % (host, bound_port), flush=True)
    try:
        while not stop.is_set() and thread.is_alive():
            try:
                processed = service.process(
                    token, tenant, project, _PROCESS_LIMIT
                )
            except Denied:
                reason[0] = "denied"
                failed.set()
                break
            except protocol.ProtocolError as exc:
                if exc.code in ("conflict", "stale", "indeterminate"):
                    reason[0] = (
                        "blocked receipt (%s): admin must resolve through "
                        "Service.admin_reject with exact id and reason code"
                        % exc.code
                    )
                else:
                    reason[0] = "error"
                failed.set()
                break
            except Exception:
                reason[0] = "error"
                failed.set()
                break
            if not processed:
                stop.wait(_IDLE_INTERVAL)
            else:
                stop.wait(_BUSY_INTERVAL)
    except KeyboardInterrupt:
        stop.set()
    finally:
        stop.set()
        server.shutdown()
        thread.join()
        server.server_close()
    if failed.is_set():
        print(reason[0] or "error", file=sys.stderr, flush=True)
        return 1
    return 0


def main(argv=None, *, bind_execution=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", required=True)
    args = parser.parse_args(argv)
    data = _read_config(args.config)
    root = data["root"]
    tenant = data["tenant"]
    project = data["project"]
    quota = data["quota_microusd"]
    token = data["coordinator_token"]
    port = data.get("port", 0)

    _require_existing_state(root, tenant, project)
    console_path = _require_console()

    try:
        service = _open_service(root, bind_execution=bind_execution)
    except Exception:
        _fail("invalid service state")

    try:
        _actor, role = service._api._authenticate_request(
            token, tenant, project
        )
    except Denied:
        _fail("denied")
    except Exception:
        _fail("denied")
    if role != "coordinator":
        _fail("denied")

    try:
        actual_quota = service._project_quota(tenant, project)
    except Exception:
        _fail("invalid service state")
    if actual_quota != quota:
        _fail("conflict")

    learning = None
    if "learning_cwd" in data:
        try:
            learning = _make_learning(
                service, tenant, project, data["learning_cwd"]
            )
        except Exception:
            _fail("invalid learning")

    library = None
    if "library_store" in data:
        try:
            library = _make_library(
                service, tenant, project, data["library_store"]
            )
        except Exception:
            _fail("invalid library store")

    diff = None
    if "inspection" in data:
        try:
            diff = _make_diff(service, data, args.config)
        except Exception:
            _fail("invalid inspection")

    def access(credential, tenant, project, cursor, limit):
        actor, role, result = service._queue_access(
            credential, tenant, project, cursor, limit
        )
        return actor, role, result, bind_execution is not None

    try:
        server = web.make_server(
            service.web_api,
            tenant,
            project,
            service.queue,
            console_path,
            port=port,
            learning=learning,
            library=library,
            diff=diff,
            access=access,
        )
    except Exception:
        _fail("invalid server")

    addr = server.server_address
    if not (isinstance(addr, tuple) and len(addr) >= 2
            and addr[0] == _LOOPBACK):
        server.server_close()
        _fail("invalid server")

    return _run(server, service, token, tenant, project)


if __name__ == "__main__":
    sys.exit(main())
