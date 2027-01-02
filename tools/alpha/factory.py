#!/usr/bin/python3 -IBS
"""Optional terminal-v1 factory component host.

Policy:
- Accept only exact `terminal-v1 factory` invocation under isolated -I and -B.
- Emit the capability record before reading any configuration or project data.
- Read only a bounded exact JSON file at HOME/.agent-control/factory.json.
- HOME must be a canonical current-user directory and not group or world
  writable. Parent must be current-user owned mode 0700. Config file must be
  current-user owned regular mode 0600 single-link and opened no-follow.
- Required exact keys: v, cwd, dev, ino, tenant, project, actor, token,
  service_root, delegates. Optional exact key execution may appear only with
  literal true.
- cwd must be canonical and match its live dev and ino. The request cwd must
  match exactly. service_root must already exist as a canonical current-user
  directory with no group or world mode bits, disjoint from the project tree.
  Configuration must be outside the project tree.
- Backend preprovision requires a private service root and private tenant and
  project directories named by UTF-8 hex. authority.sqlite must be in
  service_root. queue.sqlite, inbox.sqlite and journal.sqlite must be in the
  project directory. Each directory must be current-user owned with no group
  or world bits. Each file must be current-user owned regular single-link
  with no group or world bits. Before returning read data, verify the same
  role and pin current backend directories and files by dev and ino on top
  of permission checks.
- No project configuration, network, shell, server start, inference, or
  coordinator credential is used. Token is never displayed.
- Every operation re-reads and compares the immutable configuration and
  revalidates project cwd and service root scope. Changed policy or scope is
  denied.
- Token is checked by Service._authenticate. It must return a four item tuple
  of tenant, actor, role and projects. Tenant and actor must match the config.
  Role must be operator or reader. Project must be in projects.
- Service.request is the admission endpoint. Service.queue is called only
  through a closure that verifies tenant, project and actor scope.
- Absent execution uses plain Service. With execution literal true, lazily
  import tools.factory.host.ExecutionService for answer admission, with a
  local bind callback that always raises Denied. No coordinator credential or
  attempt runs in this process.
- Delegate resolution exposes only preapproved create records from delegates
  whose selection equals the reference and whose idempotency key differs.
- With optional reviews, Monitor also supports diff APPROVAL and
  diff APPROVAL INDEX OFFSET HASH. These commands are independent of
  execution. See plans/alpha/terminal.md for observe grants and paths.
- Supported Monitor commands are delegate REF, queue CURSOR, follow ID CURSOR,
  answer ID REV QUESTION CHOICE KEY and cancel ID REV KEY. answer is passed to
  the service boundary and fails as unsupported unless execution is enabled.

CLI contract:
- Invocation: factory.py terminal-v1 factory
- stdin: one bounded compact UTF-8 JSON request line with keys v, cwd, args.
- stdout: one capability line, then one JSON display response line.
- Unsupported invocation exits before output. Malformed requests after
  capability return a bounded display error.
"""

import copy
import json
import os
import stat
import sys

_FILE = os.path.realpath(__file__)
_ALPHA_DIR = os.path.dirname(_FILE)
if os.path.basename(_ALPHA_DIR) != "alpha":
    raise SystemExit(2)
_TOOLS_DIR = os.path.dirname(_ALPHA_DIR)
if os.path.basename(_TOOLS_DIR) != "tools":
    raise SystemExit(2)
_INSTALL_ROOT = os.path.dirname(_TOOLS_DIR)
if _INSTALL_ROOT not in sys.path:
    sys.path.insert(0, _INSTALL_ROOT)

from tools.factory import protocol
from tools.factory.monitor import Monitor
from tools.factory.service import Service
from tools.factory.team import Denied
from tools.alpha import terminal

_MAX_CONFIG = 65536
_MAX_DELEGATES = 128
_MAX_TOKEN = 4096
_MAX_ULONG = (1 << 64) - 1

_CONTROL_DIR = ".agent-control"
_CONFIG_FILE = "factory.json"
_CONFIG_KEYS = frozenset((
    "v", "cwd", "dev", "ino", "tenant", "project", "actor", "token",
    "service_root", "delegates",
))


def _reject_float(_token):
    raise ValueError("float")


def _reject_constant(_token):
    raise ValueError("constant")


def _parse_int(token):
    if len(token.lstrip("-")) > 20:
        raise ValueError("int")
    return int(token)


def _object_pairs(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise ValueError("duplicate")
        out[key] = value
    return out


def _decode_json(raw):
    if type(raw) is not bytes:
        raise ValueError("bytes")
    text = raw.decode("utf-8")
    return json.loads(
        text,
        object_pairs_hook=_object_pairs,
        parse_int=_parse_int,
        parse_float=_reject_float,
        parse_constant=_reject_constant,
    )


def _path_ok(path):
    return (
        type(path) is str
        and 0 < len(path) <= 4096
        and "\x00" not in path
        and os.path.isabs(path)
    )


def _canonical_dir(path):
    if not _path_ok(path):
        raise ValueError("path")
    if os.path.realpath(path) != path:
        raise ValueError("canonical")
    st = os.lstat(path)
    if not stat.S_ISDIR(st.st_mode):
        raise ValueError("dir")
    return st


def _verify_home(home):
    st = _canonical_dir(home)
    if st.st_uid != os.geteuid():
        raise ValueError("owner")
    if st.st_mode & 0o022:
        raise ValueError("writable")


def _home_path():
    home = os.environ.get("HOME")
    if not _path_ok(home):
        raise ValueError("home")
    home = os.path.normpath(home)
    _verify_home(home)
    return home


def _check_parent(path):
    st = os.lstat(path)
    if not stat.S_ISDIR(st.st_mode):
        raise ValueError("parent")
    if st.st_uid != os.geteuid():
        raise ValueError("owner")
    if stat.S_IMODE(st.st_mode) != 0o700:
        raise ValueError("mode")
    return st


def _check_config_stat(st):
    if not stat.S_ISREG(st.st_mode):
        raise ValueError("file")
    if st.st_uid != os.geteuid() or st.st_nlink != 1:
        raise ValueError("owner")
    if stat.S_IMODE(st.st_mode) != 0o600:
        raise ValueError("mode")
    if st.st_size > _MAX_CONFIG:
        raise ValueError("size")


def _read_config(home):
    _verify_home(home)
    parent = os.path.join(home, _CONTROL_DIR)
    parent_st = _check_parent(parent)
    path = os.path.join(parent, _CONFIG_FILE)
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        st = os.fstat(fd)
        _check_config_stat(st)
        data = bytearray()
        while len(data) <= _MAX_CONFIG:
            chunk = os.read(fd, min(8192, _MAX_CONFIG + 1 - len(data)))
            if not chunk:
                break
            data.extend(chunk)
        if len(data) > _MAX_CONFIG:
            raise ValueError("size")
        st2 = os.fstat(fd)
        _check_config_stat(st2)
        if (
            st2.st_dev != st.st_dev
            or st2.st_ino != st.st_ino
            or st2.st_size != st.st_size
            or st2.st_mtime_ns != st.st_mtime_ns
            or st2.st_ctime_ns != st.st_ctime_ns
            or len(data) != st.st_size
        ):
            raise ValueError("changed")
    finally:
        os.close(fd)
    parent2 = os.lstat(parent)
    if (
        not stat.S_ISDIR(parent2.st_mode)
        or parent2.st_uid != os.geteuid()
        or stat.S_IMODE(parent2.st_mode) != 0o700
        or parent2.st_dev != parent_st.st_dev
        or parent2.st_ino != parent_st.st_ino
    ):
        raise ValueError("parent changed")
    identity = (
        parent_st.st_dev, parent_st.st_ino,
        st.st_dev, st.st_ino,
        st.st_size, st.st_mtime_ns, st.st_ctime_ns,
    )
    return bytes(data), identity


def _parse_config(raw):
    if len(raw) > _MAX_CONFIG:
        raise ValueError("size")
    cfg = _decode_json(raw)
    if type(cfg) is not dict:
        raise ValueError("keys")
    keys = frozenset(cfg.keys())
    if keys - {"execution", "reviews"} != _CONFIG_KEYS:
        raise ValueError("keys")
    if "execution" in cfg and cfg["execution"] is not True:
        raise ValueError("execution")
    if "reviews" in cfg:
        from tools.alpha.inspection import validate
        validate(cfg)
    if type(cfg["v"]) is not int or cfg["v"] != 1:
        raise ValueError("version")
    for name in ("dev", "ino"):
        value = cfg[name]
        if type(value) is not int or value < 0 or value > _MAX_ULONG:
            raise ValueError(name)
    if not _path_ok(cfg["cwd"]) or not _path_ok(cfg["service_root"]):
        raise ValueError("path")
    for name in ("tenant", "project", "actor"):
        if not protocol._id(cfg[name]):
            raise ValueError(name)
    token = cfg["token"]
    if type(token) is not str or not token:
        raise ValueError("token")
    if len(token.encode("utf-8")) > _MAX_TOKEN:
        raise ValueError("token")
    delegates = cfg["delegates"]
    if type(delegates) is not dict or len(delegates) > _MAX_DELEGATES:
        raise ValueError("delegates")
    for ref, record in delegates.items():
        if not protocol._id(ref) or type(record) is not dict:
            raise ValueError("delegate")
        protocol.validate(record, "control")
        if (
            record.get("action") != "create"
            or record.get("project_id") != cfg["project"]
            or record.get("actor") != cfg["actor"]
            or record.get("selection") != ref
            or record.get("idempotency_key") == ref
        ):
            raise ValueError("delegate")
    return cfg


def _validate_scope(cfg, request_cwd, config_path):
    if not _path_ok(request_cwd) or request_cwd != cfg["cwd"]:
        raise Denied("denied")
    project_st = _canonical_dir(cfg["cwd"])
    if (
        project_st.st_dev != cfg["dev"]
        or project_st.st_ino != cfg["ino"]
    ):
        raise Denied("denied")
    root_st = _canonical_dir(cfg["service_root"])
    if root_st.st_uid != os.geteuid():
        raise Denied("denied")
    if stat.S_IMODE(root_st.st_mode) & 0o077:
        raise Denied("denied")
    project_id = (cfg["dev"], cfg["ino"])
    root_id = (root_st.st_dev, root_st.st_ino)
    cache = {}
    if not terminal._ancestors_safe(
            (_INSTALL_ROOT, cfg["service_root"], config_path), {project_id}, cache):
        raise Denied("denied")
    install = cache.get(_INSTALL_ROOT)
    if not (isinstance(install, tuple) and len(install) == 3 and install[2] is True):
        raise Denied("denied")
    if not terminal._ancestors_safe((cfg["cwd"],), {root_id, install[:2]}, cache):
        raise Denied("denied")
    return root_st


def _check_private_dir(path):
    try:
        st = os.lstat(path)
    except OSError:
        raise Denied("denied") from None
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.geteuid():
        raise Denied("denied")
    if stat.S_IMODE(st.st_mode) & 0o077:
        raise Denied("denied")
    return st


def _check_backend_files(service_root, tenant, project):
    service_st = _check_private_dir(service_root)
    tenant_dir = os.path.join(service_root, tenant.encode("utf-8").hex())
    tenant_st = _check_private_dir(tenant_dir)
    project_dir = os.path.join(tenant_dir, project.encode("utf-8").hex())
    project_st = _check_private_dir(project_dir)
    paths = (
        os.path.join(service_root, "authority.sqlite"),
        os.path.join(project_dir, "queue.sqlite"),
        os.path.join(project_dir, "inbox.sqlite"),
        os.path.join(project_dir, "journal.sqlite"),
    )
    files = []
    for path in paths:
        try:
            st = os.lstat(path)
        except OSError:
            raise Denied("denied") from None
        if (
            not stat.S_ISREG(st.st_mode)
            or st.st_uid != os.geteuid()
            or st.st_nlink != 1
            or stat.S_IMODE(st.st_mode) & 0o077
        ):
            raise Denied("denied")
        files.append((st.st_dev, st.st_ino))
    return (
        (service_st.st_dev, service_st.st_ino),
        (tenant_st.st_dev, tenant_st.st_ino),
        (project_st.st_dev, project_st.st_ino),
        tuple(files),
    )


def _authenticate_request(service, token, tenant, actor, project):
    try:
        auth = service._authenticate(token)
    except Exception:
        raise Denied("denied") from None
    if type(auth) is not tuple or len(auth) != 4:
        raise Denied("denied")
    auth_tenant, auth_actor, role, projects = auth
    if not (protocol._id(auth_tenant) and protocol._id(auth_actor)):
        raise Denied("denied")
    if role not in ("operator", "reader"):
        raise Denied("denied")
    if not isinstance(projects, (list, tuple, set, frozenset)):
        raise Denied("denied")
    if (
        auth_tenant != tenant
        or auth_actor != actor
        or project not in projects
    ):
        raise Denied("denied")
    return auth_tenant, auth_actor, role, projects


class _Admission:
    def __init__(self, host):
        self._host = host

    def request(self, credential, tenant, project, wire):
        host = self._host
        host._guard()
        cfg = host._config
        if (
            tenant != cfg["tenant"]
            or project != cfg["project"]
            or credential != cfg["token"]
        ):
            raise Denied("denied")
        role = host._authorize()
        result = host._service.request(credential, tenant, project, wire)
        if type(result) is dict and host._authorize() != role:
            raise Denied("denied")
        return result


class _Host:
    def __init__(self, home, request_cwd):
        self._home = home
        self._request_cwd = request_cwd
        self._config_path = os.path.join(
            home, _CONTROL_DIR, _CONFIG_FILE
        )
        raw, identity = _read_config(home)
        self._raw = raw
        self._identity = identity
        self._config = _parse_config(raw)
        root_st = _validate_scope(
            self._config, request_cwd, self._config_path
        )
        self._root_id = (root_st.st_dev, root_st.st_ino)
        self._backend = _check_backend_files(
            self._config["service_root"],
            self._config["tenant"],
            self._config["project"],
        )
        if self._config.get("execution") is True:
            from tools.factory.host import ExecutionService
            def _bind(_tenant, _project, _journal_path):
                raise Denied("denied")
            self._service = ExecutionService(
                self._config["service_root"], bind=_bind
            )
        else:
            self._service = Service(self._config["service_root"])
        admission = _Admission(self)
        self.monitor = Monitor(
            admission,
            self._config["token"],
            self._config["tenant"],
            self._config["project"],
            self._config["actor"],
            self._resolve,
            self._queue,
            diff=self._diff if "reviews" in self._config else None,
        )

    def _guard(self):
        try:
            raw, identity = _read_config(self._home)
            if raw != self._raw or identity != self._identity:
                raise Denied("denied")
            root_st = _validate_scope(
                self._config, self._request_cwd, self._config_path
            )
            if (root_st.st_dev, root_st.st_ino) != self._root_id:
                raise Denied("denied")
            backend = _check_backend_files(
                self._config["service_root"],
                self._config["tenant"],
                self._config["project"],
            )
            if backend != self._backend:
                raise Denied("denied")
        except Denied:
            raise
        except Exception:
            raise Denied("denied") from None

    def _authorize(self):
        cfg = self._config
        auth = _authenticate_request(
            self._service, cfg["token"], cfg["tenant"], cfg["actor"],
            cfg["project"]
        )
        self._guard()
        return auth[2]

    def _resolve(self, ref):
        self._guard()
        record = self._config["delegates"].get(ref)
        if record is None:
            raise protocol.ProtocolError("invalid")
        return copy.deepcopy(record)

    def _diff(self, approval, index, offset, artifact):
        try:
            from tools.alpha.inspection import read
            return read(self._config, self._authorize, approval, index, offset, artifact)
        except Exception:
            raise Denied("denied") from None

    def _queue(self, project, actor, cursor, limit):
        self._guard()
        cfg = self._config
        if project != cfg["project"] or actor != cfg["actor"]:
            raise Denied("denied")
        role = self._authorize()
        result = self._service.queue(
            cfg["token"], cfg["tenant"], cfg["project"], cursor, limit
        )
        if self._authorize() != role:
            raise Denied("denied")
        return result


def _resolver(cwd):
    try:
        home = _home_path()
        host = _Host(home, cwd)
    except Denied:
        raise
    except Exception:
        raise Denied("denied") from None
    return host.monitor


def main(argv):
    if not (
        sys.flags.isolated == 1
        and sys.flags.dont_write_bytecode == 1
    ):
        return 2
    return terminal.serve(
        argv[1:], {"factory": _resolver}, sys.stdin.buffer, sys.stdout.buffer
    )


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
