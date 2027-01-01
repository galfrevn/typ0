from dataclasses import dataclass
from hashlib import sha256
from .protocol import _id
from .snapshot import apply

MAX_HUNKS = 256
MAX_BYTES = 8 * 1024 * 1024
MODES = frozenset(("context_only", "deliver"))


@dataclass(frozen=True)
class Build:
    view: tuple
    delivery: tuple
    identity: tuple
    paths: frozenset = None
    hunks: tuple = None
    patches: tuple = None


def _digest(domain, value):
    h = sha256()
    h.update(b"D:" + domain.encode("utf-8") + b"\x00")
    stack = [("v", value)]
    while stack:
        tag, item = stack.pop()
        if tag == "v":
            if isinstance(item, str):
                data = item.encode("utf-8")
                h.update(b"S" + len(data).to_bytes(8, "big") + data)
            elif isinstance(item, int) and not isinstance(item, bool):
                data = item.to_bytes((item.bit_length() + 8) // 8, "big", signed=True)
                h.update(b"I" + len(data).to_bytes(8, "big") + data)
            elif isinstance(item, bytes):
                h.update(b"B" + len(item).to_bytes(8, "big"))
                h.update(item)
            elif isinstance(item, tuple):
                stack.append(("c", len(item)))
                for x in reversed(item):
                    stack.append(("v", x))
            else:
                raise TypeError("unsupported type")
        else:
            h.update(b"T" + item.to_bytes(8, "big"))
    return h.hexdigest()


def _apply_rev(content, hs, deliver_only):
    parts = []
    pos = 0
    for _, off, old, new, mode in hs:
        if off < pos or off + len(old) > len(content):
            raise ValueError("hunk bounds")
        if deliver_only and mode != "deliver":
            continue
        parts.append(memoryview(content)[pos:off])
        parts.append(new)
        pos = off + len(old)
    parts.append(memoryview(content)[pos:])
    return b"".join(parts)


def check(current, approved, verified):
    if not (isinstance(current, Build) and isinstance(approved, tuple) and isinstance(verified, tuple)):
        raise TypeError("invalid types")
    if not (current.identity == approved == verified):
        return False
    if len(current.identity) != 10:
        raise ValueError("identity shape")
    for v in current.identity[:4]:
        if not _id(v):
            raise ValueError("invalid id")
    if _digest("view", current.view) != current.identity[7]:
        return False
    if _digest("delivery", current.delivery) != current.identity[9]:
        return False
    return True


def _checkids(*vals):
    for v in vals:
        if not _id(v):
            raise ValueError("invalid id")


def _validate(hunks, paths, base_map):
    if not isinstance(hunks, tuple) or len(hunks) > MAX_HUNKS:
        raise ValueError("hunks")
    seen, total, prev = set(), 0, None
    ranges = {}
    for h in hunks:
        if not (isinstance(h, tuple) and len(h) == 5):
            raise ValueError("hunk")
        path, off, old, new, mode = h
        if not (isinstance(path, str) and path in paths):
            raise ValueError("path")
        if not (isinstance(off, int) and off >= 0):
            raise ValueError("offset")
        if not (isinstance(old, bytes) and isinstance(new, bytes)):
            raise ValueError("bytes")
        if old == new or mode not in MODES:
            raise ValueError("hunk")
        if path not in base_map:
            raise ValueError("stale")
        key = (path, off)
        if key in seen or (prev is not None and key <= prev):
            raise ValueError("ordering")
        seen.add(key)
        prev = key
        c = base_map[path]
        if off + len(old) > len(c) or c[off:off + len(old)] != old:
            raise ValueError("stale")
        total += len(old) + len(new)
        if total > MAX_BYTES:
            raise ValueError("size")
        ranges.setdefault(path, []).append((off, off + len(old)))
    for rs in ranges.values():
        rs.sort()
        for a, b in zip(rs, rs[1:]):
            if b[0] < a[1]:
                raise ValueError("overlap")


def build(base, paths, hunks, patches, *, head, destination, policy, verifier):
    _checkids(head, destination, policy, verifier)
    if not isinstance(paths, frozenset) or not all(isinstance(p, str) for p in paths):
        raise ValueError("paths")
    base_map = dict(base)
    if tuple(sorted(base_map.items())) != tuple(base):
        raise ValueError("base canonical")
    if apply(base, (), writable=frozenset()) != base:
        raise ValueError("base invalid")
    _validate(hunks, paths, base_map)
    if any(h[4] == "context_only" for h in hunks) and patches:
        raise ValueError("context_only forbids patches")
    if not isinstance(patches, tuple):
        raise ValueError("patches")
    for p in patches:
        if not (isinstance(p, tuple) and len(p) == 3):
            raise ValueError("patch")
        fn, sha, repl = p
        if not (isinstance(fn, str) and fn in paths and
                isinstance(sha, str) and isinstance(repl, bytes)):
            raise ValueError("patch")
    by_path = {}
    for h in hunks:
        by_path.setdefault(h[0], []).append(h)
    view_map, delivery_map = {}, {}
    for p in paths:
        if p not in base_map:
            raise ValueError("path not in base")
        c = base_map[p]
        hs = by_path.get(p, ())
        view_map[p] = _apply_rev(c, hs, False)
        delivery_map[p] = _apply_rev(c, hs, True)
    view_tree = tuple(sorted(view_map.items()))
    deliv_subset = tuple(sorted(delivery_map.items()))
    if apply(view_tree, (), writable=frozenset()) != view_tree:
        raise ValueError("view invalid")
    if apply(deliv_subset, (), writable=frozenset()) != deliv_subset:
        raise ValueError("delivery invalid")
    patched = apply(deliv_subset, patches, writable=frozenset(paths))
    patched_map = dict(patched)
    merged = [(fn, patched_map.get(fn, c)) for fn, c in base]
    base_names = set(base_map)
    for fn, c in patched:
        if fn not in base_names:
            merged.append((fn, c))
    full_delivery = tuple(sorted(merged))
    if apply(full_delivery, (), writable=frozenset()) != full_delivery:
        raise ValueError("full invalid")
    identity = (
        head, destination, policy, verifier,
        _digest("base", tuple(base)),
        _digest("paths", tuple(sorted(paths))),
        _digest("hunks", hunks),
        _digest("view", view_tree),
        _digest("patches", patches),
        _digest("delivery", full_delivery),
    )
    return Build(view_tree, full_delivery, identity, paths, hunks, patches)


def reproduce(base, candidate):
    if not isinstance(candidate, Build):
        return False
    try:
        head, destination, policy, verifier = candidate.identity[:4]
        rebuilt = build(
            base,
            candidate.paths,
            candidate.hunks,
            candidate.patches,
            head=head,
            destination=destination,
            policy=policy,
            verifier=verifier,
        )
        return rebuilt == candidate
    except BaseException:
        return False
