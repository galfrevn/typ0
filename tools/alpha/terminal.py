"""Trusted host library for the optional terminal component display protocol.

Install this module and its trusted route module outside the project tree. A
minimal installed wrapper imports the trusted route mapping and runs:

    serve(sys.argv[1:], routes, sys.stdin.buffer, sys.stdout.buffer)

The wrapper passes `terminal-v1` and one component name in argv. The mapping
maps each installed component to a resolver(cwd) returning an authorized
callable(args)->str. The resolver performs authorization under the component
protocol; cwd is only an absolute canonical selector. The helper writes and
flushes the capability record, reads one bounded request line, then writes one
bounded display response. Denials and handler failures become a fixed display
error.
"""
import json
import os
import stat

__all__ = ["serve"]

_MAX_RECORD = 4096
_FIXED_ERROR = "Component request failed."
_BIDI = frozenset((
    0x061C, 0x200E, 0x200F,
    0x202A, 0x202B, 0x202C, 0x202D, 0x202E,
    0x2066, 0x2067, 0x2068, 0x2069,
))


def _ancestors_safe(paths, project_ids, cache=None):
    cache = {} if cache is None else cache
    for path in paths:
        if not isinstance(path, str) or not os.path.isabs(path):
            return False
        p = path
        leaf = True
        while p:
            if p in cache:
                entry = cache[p]
            else:
                try:
                    st = os.lstat(p)
                except FileNotFoundError:
                    entry = False
                except OSError:
                    entry = None
                else:
                    if stat.S_ISLNK(st.st_mode):
                        entry = None
                    elif stat.S_ISREG(st.st_mode):
                        if st.st_nlink != 1:
                            entry = None
                        else:
                            entry = (st.st_dev, st.st_ino, False)
                    elif stat.S_ISDIR(st.st_mode):
                        entry = (st.st_dev, st.st_ino, True)
                    else:
                        entry = None
                cache[p] = entry
            if entry is None:
                return False
            if entry is not False:
                ident = (entry[0], entry[1])
                if ident in project_ids:
                    return False
                if not leaf and not entry[2]:
                    return False
            parent = os.path.dirname(p)
            if parent == p:
                break
            p = parent
            leaf = False
    return True


def _valid_component(name):
    if not isinstance(name, str) or not (1 <= len(name) <= 64):
        return False
    if not ("a" <= name[0] <= "z"):
        return False
    for ch in name[1:]:
        if not ("a" <= ch <= "z" or "0" <= ch <= "9" or ch == "-"):
            return False
    return True


def _unsafe(value, allow_lf):
    for ch in value:
        code = ord(ch)
        if allow_lf and code == 0x0A:
            continue
        if code < 0x20 or code == 0x7F or 0x80 <= code <= 0x9F:
            return True
        if 0xD800 <= code <= 0xDFFF or code in _BIDI:
            return True
    return False


def _safe_scalar(value):
    return isinstance(value, str) and not _unsafe(value, False)


def _valid_display(value):
    if not isinstance(value, str) or not value.strip():
        return False
    return not _unsafe(value, True)


def _valid_cwd(cwd):
    if not isinstance(cwd, str) or not cwd:
        return False
    if _unsafe(cwd, False):
        return False
    if not os.path.isabs(cwd) or cwd.startswith("//"):
        return False
    return os.path.normpath(cwd) == cwd


def _pairs_no_dup(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError
        result[key] = value
    return result


def _reject_constant(_value):
    raise ValueError


def _compact_json(text):
    in_string = False
    escaped = False
    for ch in text:
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
        else:
            if ch == '"':
                in_string = True
            elif ch in " \t\r\n":
                return False
    return True


def _read_line(stream):
    try:
        raw = stream.readline(_MAX_RECORD + 1)
    except Exception:
        return None
    if not isinstance(raw, bytes):
        return None
    if not raw or len(raw) > _MAX_RECORD or raw[-1:] != b"\n":
        return None
    if b"\n" in raw[:-1]:
        return None
    return raw


def _parse_request(raw):
    if not raw or len(raw) > _MAX_RECORD or raw[-1:] != b"\n":
        return None
    body = raw[:-1]
    for byte in body:
        if byte < 0x20 or byte == 0x7F:
            return None
    try:
        text = body.decode("utf-8")
    except UnicodeDecodeError:
        return None
    if not _compact_json(text):
        return None
    try:
        obj = json.loads(
            text,
            object_pairs_hook=_pairs_no_dup,
            parse_constant=_reject_constant,
        )
    except Exception:
        return None
    if not isinstance(obj, dict):
        return None
    if list(obj.keys()) != ["v", "cwd", "args"]:
        return None
    if type(obj["v"]) is not int or obj["v"] != 1:
        return None
    cwd = obj["cwd"]
    args = obj["args"]
    if not _valid_cwd(cwd) or not _safe_scalar(args):
        return None
    return cwd, args


def _encode_record(obj):
    try:
        raw = json.dumps(
            obj,
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8") + b"\n"
    except Exception:
        return None
    if len(raw) > _MAX_RECORD:
        return None
    return raw


def _write_record(stream, raw):
    if raw is None:
        return False
    try:
        written = stream.write(raw)
        stream.flush()
    except Exception:
        return False
    return written is None or written == len(raw)


def _emit_fixed(stdout):
    raw = _encode_record({"v": 1, "text": _FIXED_ERROR})
    return _write_record(stdout, raw)


def _serve(argv, routes, stdin, stdout):
    if not isinstance(argv, (list, tuple)) or len(argv) != 2:
        return 2
    if argv[0] != "terminal-v1":
        return 2
    component = argv[1]
    if not _valid_component(component):
        return 2
    try:
        if component not in routes:
            return 2
        resolver = routes[component]
    except Exception:
        return 2
    if not callable(resolver):
        return 2

    capability = _encode_record({"v": 1, "component": component})
    if capability is None:
        return 2
    if not _write_record(stdout, capability):
        return 1

    raw = _read_line(stdin)
    if raw is None:
        return 2
    parsed = _parse_request(raw)
    if parsed is None:
        return 2
    cwd, args = parsed

    try:
        handler = resolver(cwd)
    except KeyboardInterrupt:
        return 130
    except BaseException:
        return 0 if _emit_fixed(stdout) else 1

    if not callable(handler):
        return 0 if _emit_fixed(stdout) else 1

    try:
        text = handler(args)
    except KeyboardInterrupt:
        return 130
    except BaseException:
        return 0 if _emit_fixed(stdout) else 1

    if (not isinstance(text, str) or len(text) > _MAX_RECORD or
            not _valid_display(text)):
        return 0 if _emit_fixed(stdout) else 1

    response = _encode_record({"v": 1, "text": text})
    if response is None:
        return 0 if _emit_fixed(stdout) else 1
    if not _write_record(stdout, response):
        return 1
    return 0


def serve(argv, routes, stdin, stdout):
    """Run one terminal component display exchange.

    argv excludes the program name and must be `["terminal-v1", component]`.
    stdin and stdout are binary pipes. routes maps component names to trusted
    resolver(cwd) functions returning authorized callable(args)->str.
    """
    try:
        return _serve(argv, routes, stdin, stdout)
    except KeyboardInterrupt:
        return 130
    except Exception:
        return 2
