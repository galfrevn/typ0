from __future__ import annotations

import contextlib
import hashlib
import os
import re
import stat
from typing import Any

MAX_FILES = 256
MAX_FILE_BYTES = 1024 * 1024
MAX_TOTAL_BYTES = 8 * 1024 * 1024
MAX_PATH_COMPONENTS = 32
MAX_PATH_CHARS = 512
MAX_COMPONENT_CHARS = 128
MAX_IGNORED = 64
COMPONENT_CHARS = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_.-"
COMPONENT_FIRST = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_"
DENY_SEGMENTS = frozenset(
    ("hook", "hooks", "private", "corpus", "corpora", "secret", "secrets",
     "credential", "credentials", "build", "vendor", "node_modules")
)
SECRET_EXTENSIONS = (".env", ".pem", ".key", ".p12")
SECRET_NAME_WORDS = ("password", "passwd", "secret", "token", "apikey", "api_key", "credential")
KEY_PREFIXES = ("sk-", "pk-", "ghp_", "github_pat_", "AKIA", "xoxb-", "xoxp-", "glpat-", "AIza")


def _bad(msg: str) -> None:
    raise ValueError(msg)


def _check_component(comp: str) -> None:
    if not comp or len(comp) > MAX_COMPONENT_CHARS or comp[0] not in COMPONENT_FIRST:
        _bad("component")
    if comp.endswith(".") or any(c not in COMPONENT_CHARS for c in comp):
        _bad("component")


def _check_path(p: Any, ignored: frozenset[str]) -> list[str]:
    if type(p) is not str or not p or len(p) > MAX_PATH_CHARS:
        _bad("path")
    if p.startswith("/") or "\\" in p:
        _bad("path absolute or backslash")
    parts = p.split("/")
    if len(parts) > MAX_PATH_COMPONENTS:
        _bad("path components")
    for comp in parts:
        _check_component(comp)
    low_parts = p.casefold().split("/")
    for i in range(1, len(low_parts) + 1):
        if "/".join(low_parts[:i]) in ignored:
            _bad("ignored")
    for seg in low_parts:
        if seg in DENY_SEGMENTS:
            _bad("denied segment")
    name = low_parts[-1]
    stem = name.rsplit(".", 1)[0] if "." in name else name
    if name == "env" or name.startswith(("dockerfile", "makefile")):
        _bad("secret file")
    if name.endswith(SECRET_EXTENSIONS) or any(w in stem for w in SECRET_NAME_WORDS):
        _bad("secret name")
    return parts


_CONTROL_B = re.compile(rb'[\x00-\x08\x0b-\x1f\x7f]')
_CONTROL_S = re.compile(r'[\x00-\x08\x0b-\x1f\x7f\x80-\x9f]')
_TAIL_B = re.compile(b"[A-Za-z0-9_-]+")
_WORDS = ("api_key", "apikey", "access_key", "secret_key", "auth_token", "password")
_WORDS_B = tuple(w.encode("ascii") for w in _WORDS)
_KEY_PREFIXES_B = tuple(p.encode("ascii") for p in KEY_PREFIXES)


def _check_content(data: bytes) -> None:
    if type(data) is not bytes or len(data) > MAX_FILE_BYTES:
        _bad("content")
    is_ascii = data.isascii()
    if is_ascii:
        if _CONTROL_B.search(data):
            _bad("control char")
        seq = data
    else:
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            _bad("utf8")
        if _CONTROL_S.search(text):
            _bad("control char")
        seq = text
    prefixes = _KEY_PREFIXES_B if is_ascii else KEY_PREFIXES
    for pref, pref_seq in zip(KEY_PREFIXES, prefixes):
        idx = 0
        while True:
            idx = seq.find(pref_seq, idx)
            if idx < 0:
                break
            end = idx + len(pref_seq)
            need = 20 if pref in ("sk-", "pk-") else 10
            tail = seq[end:end + need]
            if len(tail) == need:
                if is_ascii:
                    if _TAIL_B.fullmatch(tail):
                        _bad("secret key")
                elif all(c.isalnum() or c in "-_" for c in tail):
                    _bad("secret key")
            idx = end
    low = data.lower() if is_ascii else seq.casefold()
    words = _WORDS_B if is_ascii else _WORDS
    spaces = (32, 9) if is_ascii else " \t"
    equals = (61, 58) if is_ascii else ("=", ":")
    for w in words:
        pos = 0
        while True:
            pos = low.find(w, pos)
            if pos < 0:
                break
            end = pos + len(w)
            while end < len(low) and low[end] in spaces:
                end += 1
            if end < len(low) and low[end] in equals:
                _bad("secret assignment")
            pos = pos + len(w)


def _open_fd(root: int, parts: list[str], stack: contextlib.ExitStack) -> int:
    fd = root
    base = os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK
    try:
        for i, name in enumerate(parts):
            is_last = i == len(parts) - 1
            nfd = os.open(name, base | (0 if is_last else os.O_DIRECTORY), dir_fd=fd)
            if not is_last:
                st = os.fstat(nfd)
                if not stat.S_ISDIR(st.st_mode):
                    os.close(nfd)
                    _bad("not dir")
                stack.callback(os.close, nfd)
                fd = nfd
            else:
                return nfd
    except OSError as exc:
        raise ValueError("open failed") from exc
    _bad("open")


def _read_regular(fd: int) -> bytes:
    st = os.fstat(fd)
    if not stat.S_ISREG(st.st_mode):
        _bad("not regular")
    if st.st_nlink != 1:
        _bad("hardlink")
    if st.st_mode & (stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH):
        _bad("executable")
    chunks: list[bytes] = []
    total = 0
    with os.fdopen(fd, "rb", closefd=False) as f:
        while True:
            b = f.read(65536)
            if not b:
                break
            total += len(b)
            if total > MAX_FILE_BYTES:
                _bad("file too big")
            chunks.append(b)
    data = b"".join(chunks)
    st2 = os.fstat(fd)
    if (st2.st_size, st2.st_mtime_ns, st2.st_ino, st2.st_dev) != (
        st.st_size, st.st_mtime_ns, st.st_ino, st.st_dev
    ) or len(data) != st.st_size:
        _bad("changed mid read")
    return data


def _check_ignored(ignored: Any) -> frozenset[str]:
    if type(ignored) is not frozenset or len(ignored) > MAX_IGNORED:
        _bad("ignored")
    out: set[str] = set()
    for x in ignored:
        if type(x) is not str or not x or len(x) > MAX_PATH_CHARS:
            _bad("ignored item")
        if x.startswith("/") or "\\" in x:
            _bad("ignored path")
        for comp in x.split("/"):
            _check_component(comp)
        out.add(x.casefold().rstrip("/"))
    return frozenset(out)


def _validate_items(items: Any, label: str, bound: int) -> list[str]:
    if type(items) is not frozenset or len(items) > bound:
        _bad(label)
    if any(type(x) is not str for x in items):
        _bad(label + " item")
    return sorted(items)


def snapshot(
    root: int,
    paths: Any,
    *,
    permitted: frozenset[str],
    ignored: frozenset[str],
) -> tuple[tuple[str, bytes], ...]:
    if type(root) is not int or root < 0:
        _bad("root fd")
    try:
        st_root = os.fstat(root)
    except OSError as exc:
        raise ValueError("root fd invalid") from exc
    if not stat.S_ISDIR(st_root.st_mode):
        _bad("root not dir")
    _validate_items(permitted, "permitted", MAX_FILES)
    norm_ignored = _check_ignored(ignored)
    if type(paths) not in (list, tuple, set, frozenset):
        _bad("paths type")
    path_list = paths
    if not path_list or len(path_list) > MAX_FILES:
        _bad("paths count")
    seen: set[str] = set()
    out: list[tuple[str, bytes]] = []
    total = 0
    for p in path_list:
        if type(p) is not str or p not in permitted:
            _bad("not permitted")
        parts = _check_path(p, norm_ignored)
        key = p.casefold()
        if key in seen:
            _bad("duplicate")
        seen.add(key)
        with contextlib.ExitStack() as stack:
            fd = _open_fd(root, parts, stack)
            stack.callback(os.close, fd)
            data = _read_regular(fd)
        _check_content(data)
        total += len(data)
        if total > MAX_TOTAL_BYTES:
            _bad("total too big")
        out.append((p, data))
    out.sort(key=lambda x: x[0])
    return tuple(out)


def apply(
    snap: Any,
    patches: Any,
    *,
    writable: frozenset[str],
) -> tuple[tuple[str, bytes], ...]:
    if type(snap) is not tuple or not snap or len(snap) > MAX_FILES:
        _bad("snap")
    _validate_items(writable, "writable", MAX_FILES)
    if type(patches) not in (list, tuple, set, frozenset):
        _bad("patches type")
    patch_list = patches
    if len(patch_list) > MAX_FILES:
        _bad("too many patches")
    index: dict[str, tuple[str, bytes]] = {}
    total = 0
    for e in snap:
        if type(e) is not tuple or len(e) != 2:
            _bad("entry")
        p, d = e
        if type(p) is not str or type(d) is not bytes:
            _bad("entry types")
        _check_path(p, frozenset())
        _check_content(d)
        k = p.casefold()
        if k in index:
            _bad("dup snap")
        index[k] = (p, d)
        total += len(d)
    if total > MAX_TOTAL_BYTES:
        _bad("total too big")
    result: dict[str, tuple[str, bytes]] = dict(index)
    touched: set[str] = set()
    for item in patch_list:
        if type(item) is not tuple or len(item) != 3:
            _bad("patch")
        p, od, repl = item
        if type(p) is not str or type(repl) is not bytes:
            _bad("patch types")
        if type(od) is not str or len(od) != 64 or any(c not in "0123456789abcdef" for c in od):
            _bad("digest")
        _check_path(p, frozenset())
        if p not in writable:
            _bad("not writable")
        k = p.casefold()
        if k in touched:
            _bad("dup patch")
        touched.add(k)
        if k not in result:
            _bad("missing")
        cur_p, cur_d = result[k]
        if cur_p != p or hashlib.sha256(cur_d).hexdigest() != od:
            _bad("patch mismatch")
        _check_content(repl)
        total += len(repl) - len(cur_d)
        if total > MAX_TOTAL_BYTES:
            _bad("total too big")
        result[k] = (p, repl)
    return tuple(result[k] for k in sorted(result, key=lambda k: result[k][0]))
