"""Compose compatible immutable-base builds.

compose(base, candidates, *, verify_one, verify_combined, live) combines 2..32
reproducible trees.Build objects. Callbacks receive one Build and return a fresh
verdict.Result whose outcome is "success" and whose identity equals that Build.
live() must return True before work and again before success. The result is an
Outcome(status, build, reason) namedtuple; build is non-None only on success.
"""
from collections import namedtuple

from . import trees, verdict


Outcome = namedtuple("Outcome", ("status", "build", "reason"))


def _fail(status, reason):
    return Outcome(status, None, reason)


def _live(live):
    if not callable(live):
        return False
    try:
        return live() is True
    except Exception:
        return False


def _valid_build_shape(item):
    if type(item) is not trees.Build:
        return False
    ident = item.identity
    if type(ident) is not tuple or len(ident) != 10:
        return False
    if any(type(x) is not str for x in ident):
        return False
    paths = item.paths
    if type(paths) is not frozenset:
        return False
    if any(type(p) is not str for p in paths):
        return False
    hunks = item.hunks
    if type(hunks) is not tuple:
        return False
    for h in hunks:
        if type(h) is not tuple or len(h) != 5:
            return False
        path, off, old, new, mode = h
        if type(path) is not str:
            return False
        if type(off) is not int:
            return False
        if type(old) is not bytes:
            return False
        if type(new) is not bytes:
            return False
        if type(mode) is not str:
            return False
    patches = item.patches
    if type(patches) is not tuple:
        return False
    for p in patches:
        if type(p) is not tuple or len(p) != 3:
            return False
        fn, sha, repl = p
        if type(fn) is not str:
            return False
        if type(sha) is not str:
            return False
        if type(repl) is not bytes:
            return False
    return True


def _accepted(base, candidate):
    if not _valid_build_shape(candidate):
        return False
    return trees.reproduce(base, candidate) is True


def _verified(result, build):
    return (
        type(result) is verdict.Result
        and result.outcome == "success"
        and type(result.identity) is tuple
        and result.identity == build.identity
    )


def _conflicts(items):
    conflicts = set()
    seen = set()
    ranges = {}
    context_paths = set()
    patch_paths = set()
    reads = []
    writes = []
    for item in items:
        read_set = set(item.paths)
        write_set = set()
        for hunk in item.hunks:
            path, offset, old, new, mode = hunk
            key = (path, offset)
            if key in seen:
                conflicts.add("hunk")
            seen.add(key)
            ranges.setdefault(path, []).append((offset, offset + len(old)))
            if mode == "context_only":
                context_paths.add(path)
            elif mode == "deliver":
                write_set.add(path)
        for patch in item.patches:
            fn = patch[0]
            patch_paths.add(fn)
            write_set.add(fn)
        reads.append(read_set)
        writes.append(write_set)
    for spans in ranges.values():
        spans.sort(key=lambda s: s[0])
        for left, right in zip(spans, spans[1:]):
            if right[0] < left[1]:
                conflicts.add("hunk")
                break
    n = len(items)
    for i in range(n):
        for j in range(n):
            if i == j:
                continue
            if writes[i] & reads[j]:
                conflicts.add("write_read")
            if i < j and (writes[i] & writes[j]):
                conflicts.add("write_write")
    if context_paths & patch_paths:
        conflicts.add("context_only_patch")
    return conflicts


def compose(base, candidates, *, verify_one, verify_combined, live):
    if type(candidates) not in (tuple, list):
        return _fail("refused", "candidates")
    if not 2 <= len(candidates) <= 32:
        return _fail("refused", "candidates")
    if not _live(live):
        return _fail("refused", "live")
    if not callable(verify_one):
        return _fail("refused", "verify_one")
    if not callable(verify_combined):
        return _fail("refused", "verify_combined")
    raw = tuple(candidates)
    if any(not _valid_build_shape(item) for item in raw):
        return _fail("refused", "candidate_type")
    for item in raw:
        if not _accepted(base, item):
            return _fail("refused", "stale")
    items = tuple(sorted(raw, key=lambda item: item.identity))
    common = items[0].identity[:4]
    if any(item.identity[:4] != common for item in items):
        return _fail("conflict", "identity")
    conflicts = _conflicts(items)
    if conflicts:
        return _fail("conflict", ",".join(sorted(conflicts)))
    paths = frozenset().union(*(item.paths for item in items))
    hunks = tuple(sorted(
        (hunk for item in items for hunk in item.hunks),
        key=lambda hunk: (hunk[0], hunk[1]),
    ))
    patches = tuple(sorted(
        (patch for item in items for patch in item.patches),
        key=lambda patch: (patch[0], patch[1], patch[2]),
    ))
    head, destination, policy, verifier = common
    try:
        combined = trees.build(
            base, paths, hunks, patches,
            head=head, destination=destination,
            policy=policy, verifier=verifier,
        )
    except Exception:
        return _fail("refused", "build")
    if type(combined) is not trees.Build:
        return _fail("refused", "build")
    for item in items:
        if not _live(live):
            return _fail("refused", "live")
        try:
            result = verify_one(item)
        except Exception:
            return _fail("refused", "verify_one")
        if not _verified(result, item):
            return _fail("refused", "verify_one")
    if not _live(live):
        return _fail("refused", "live")
    try:
        result = verify_combined(combined)
    except Exception:
        return _fail("refused", "verify_combined")
    if not _verified(result, combined):
        return _fail("refused", "verify_combined")
    if not _live(live):
        return _fail("refused", "live")
    return Outcome("success", combined, "")
