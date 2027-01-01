"""Validate a private custodian manifest and print digest and aggregate counts."""
import hashlib
import json
import os
import stat
import sys

_LIMIT = 4 * 1024 * 1024
_TOPS = {"v", "windows", "entries"}
_SPLITS = ("development", "selection", "final")
_ENTRY = {"split", "project", "fork_group", "family", "sequence", "time", "digest", "case_id", "provenance"}


def _fail():
    sys.exit(2)


def _is_id(v):
    return isinstance(v, str) and 0 < len(v) <= 64 and all(c in "abcdefghijklmnopqrstuvwxyz0123456789-_" for c in v)


class _Dup(Exception):
    pass


def _pairs(pairs):
    seen = {}
    for k, v in pairs:
        if k in seen:
            raise _Dup()
        seen[k] = v
    return seen


def _fingerprint(st):
    return (st.st_size, st.st_mode, st.st_nlink, st.st_uid,
            st.st_mtime_ns, st.st_ctime_ns)


def _load(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
            raise ValueError
        if st.st_uid != os.getuid() or stat.S_IMODE(st.st_mode) != 0o600:
            raise ValueError
        if st.st_size < 0 or st.st_size > _LIMIT:
            raise ValueError
        fp = _fingerprint(st)
        with os.fdopen(fd, "rb", closefd=False) as f:
            raw = f.read(st.st_size)
        if len(raw) != st.st_size or _fingerprint(os.fstat(fd)) != fp:
            raise ValueError
        visible = os.stat(path, follow_symlinks=False)
        if not os.path.samestat(st, visible) or _fingerprint(visible) != fp:
            raise ValueError
    finally:
        os.close(fd)
    try:
        return json.loads(raw.decode("utf-8"), object_pairs_hook=_pairs), raw
    except Exception:
        raise ValueError


def _intervals(windows):
    out = {}
    for s in _SPLITS:
        iv = windows.get(s)
        if not isinstance(iv, list) or len(iv) != 2:
            raise ValueError
        a, b = iv
        if not (isinstance(a, int) and isinstance(b, int)) or isinstance(a, bool) or isinstance(b, bool):
            raise ValueError
        if a <= 0 or b <= a:
            raise ValueError
        out[s] = (a, b)
    for i in range(len(_SPLITS) - 1):
        if out[_SPLITS[i]][1] > out[_SPLITS[i + 1]][0]:
            raise ValueError
    return out


def _validate(doc, windows):
    if not isinstance(doc, dict) or set(doc) != _TOPS:
        raise ValueError
    if doc["v"] != 1 or not isinstance(doc["v"], int) or isinstance(doc["v"], bool):
        raise ValueError
    if not isinstance(doc["windows"], dict) or set(doc["windows"]) != set(_SPLITS):
        raise ValueError
    entries = doc["entries"]
    if not isinstance(entries, list) or not entries:
        raise ValueError

    owner = {"project": {}, "fork_group": {}, "family": {}, "sequence": {}}
    group_by_project = {}
    project_by_sequence = {}
    digests = set()
    cases = set()
    times = {s: {} for s in _SPLITS}
    counts = {s: 0 for s in _SPLITS}

    for e in entries:
        if not isinstance(e, dict) or set(e) != _ENTRY:
            raise ValueError
        split = e["split"]
        if split not in _SPLITS:
            raise ValueError
        for k in ("project", "fork_group", "family", "sequence", "case_id", "provenance"):
            if not _is_id(e[k]):
                raise ValueError
        dg = e["digest"]
        if not isinstance(dg, str) or len(dg) != 64 or any(c not in "0123456789abcdef" for c in dg):
            raise ValueError
        t = e["time"]
        if not isinstance(t, int) or isinstance(t, bool):
            raise ValueError
        lo, hi = windows[split]
        if not (lo <= t < hi):
            raise ValueError

        if group_by_project.setdefault(e["project"], e["fork_group"]) != e["fork_group"] or project_by_sequence.setdefault(e["sequence"], e["project"]) != e["project"]:
            raise ValueError

        for k in owner:
            prev = owner[k].get(e[k])
            if prev is None:
                owner[k][e[k]] = split
            elif prev != split:
                raise ValueError
        if e["digest"] in digests or e["case_id"] in cases:
            raise ValueError
        digests.add(e["digest"])
        cases.add(e["case_id"])

        prev_t = times[split].get(e["sequence"])
        if prev_t is not None and t <= prev_t:
            raise ValueError
        times[split][e["sequence"]] = t
        counts[split] += 1

    if any(counts[s] == 0 for s in _SPLITS):
        raise ValueError
    return counts


def main(argv):
    if len(argv) != 2:
        _fail()
    try:
        doc, raw = _load(argv[1])
        if not isinstance(doc, dict):
            raise ValueError
        windows = _intervals(doc.get("windows", {}))
        counts = _validate(doc, windows)
    except Exception:
        _fail()
    print(json.dumps({"sha256": hashlib.sha256(raw).hexdigest(), "counts": counts}, sort_keys=True))


if __name__ == "__main__":
    main(sys.argv)
