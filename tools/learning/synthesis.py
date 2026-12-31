from tools.learning.commands import register
from tools.factory.scenarios import check

ADAPTER_VERSION = "l05-01/1"
MAX = 16
_KINDS = ("strict", "parts", "consumer")


def _need(x):
    if not x:
        raise ValueError("rejected")


def _id_ok(v):
    return type(v) is str and 0 < len(v) <= 256


def _field_ok(fields, allow_none_pos=False):
    _need(type(fields) is tuple and len(fields) == 5)
    name, cat, desc, vis, pos = fields
    _need(_id_ok(name))
    _need(type(cat) is str and cat in ("basic", "advanced"))
    _need(type(desc) is str and 1 <= len(desc) <= 80 and "|" not in desc)
    _need(all(32 <= ord(c) < 127 for c in desc))
    _need(type(vis) is str and vis in ("public", "internal"))
    if allow_none_pos and pos is None:
        pass
    else:
        _need(type(pos) is int and not isinstance(pos, bool) and 0 <= pos <= 256)
    return name, cat, desc, vis, pos


def _rec(capture, actor, fid):
    r = capture.get(fid, actor)
    _need(type(r) is dict and r.get("kind") == "accepted")
    _need(r.get("actor") == actor)
    s = r.get("sample")
    _need(type(s) is tuple and len(s) == 4)
    _need(
        _id_ok(s[0])
        and _id_ok(s[1])
        and type(s[2]) is int
        and s[2] > 0
        and _id_ok(s[3])
    )
    _need(r.get("id") == fid)
    return s


def _eligible(rows):
    return len({r["ch"] for r in rows}) >= 3 and len({r["name"] for r in rows}) >= 2


def _h_valid(h):
    _need(type(h) is tuple and len(h) == 3)
    kind, tuples, eids = h
    _need(type(kind) is str and kind in _KINDS)
    _need(type(tuples) is tuple and len(tuples) > 0)
    _need(type(eids) is tuple and len(eids) > 0)
    _need(len(set(eids)) == len(eids))
    _need(all(_id_ok(e) for e in eids))
    for x in tuples:
        _need(type(x) is tuple and len(x) == 4)
        if kind in ("strict", "parts"):
            c, v, p, s = x
            _need(type(c) is str and c in ("basic", "advanced"))
            _need(type(v) is str and v in ("public", "internal"))
            _need(type(p) is int and not isinstance(p, bool) and 0 <= p <= 256)
            _need(type(s) is bool)
        else:
            s, c, v, p = x
            _need(type(s) is bool)
            _need(type(c) is str and c in ("basic", "advanced"))
            _need(type(v) is str and v in ("public", "internal"))
            _need(type(p) is int and not isinstance(p, bool) and 0 <= p <= 256)
    return True


def _bind_valid(b):
    _need(type(b) is tuple and len(b) == 3)
    eid, fid, sample = b
    _need(_id_ok(eid) and _id_ok(fid))
    _need(type(sample) is tuple and len(sample) == 4)
    _need(
        _id_ok(sample[0])
        and _id_ok(sample[1])
        and type(sample[2]) is int
        and sample[2] > 0
        and _id_ok(sample[3])
    )
    return True


class _Trained:
    __slots__ = ("_state",)

    def __init__(self, state):
        object.__setattr__(self, "_state", state)

    def __setattr__(self, name, value):
        raise AttributeError("frozen")

    def __delattr__(self, name):
        raise AttributeError("frozen")


def learn(capture, actor, demos, digest, attest, version=ADAPTER_VERSION):
    _need(_id_ok(actor) and type(version) is str and version == ADAPTER_VERSION)
    _need(type(digest) is bytes and len(digest) == 32 and callable(attest))
    _need(type(demos) in (list, tuple) and 3 <= len(demos) <= MAX)

    rows, fids, changes, eids = [], set(), set(), set()
    project = None

    for d in demos:
        _need(type(d) is tuple and len(d) == 5)
        fid, before, after, fields, sig = d
        _need(_id_ok(fid) and fid not in fids)
        fids.add(fid)
        _need(type(before) is bytes and type(after) is bytes)
        _need(type(sig) is bool)
        name, cat, desc, vis, pos = _field_ok(fields, False)
        s = _rec(capture, actor, fid)
        project = s[0] if project is None else project
        _need(s[0] == project)
        _need(vis != "")
        _need(
            check(
                before,
                after,
                name,
                cat,
                desc,
                vis,
                pos,
                protected_before=digest,
                protected_after=digest,
            )
        )
        _need(s[1] not in changes)
        changes.add(s[1])
        eid = attest(fid, s, before, after, fields, sig)
        _need(_id_ok(eid) and eid not in eids)
        eids.add(eid)
        rows.append(
            {
                "fid": fid,
                "sample": s,
                "ch": s[1],
                "name": name,
                "t": (cat, vis, pos, sig),
                "eid": eid,
            }
        )

    _need(project is not None and len(changes) == len(demos) >= 3)
    _need(len(eids) == len(demos))

    binds = tuple(sorted((r["eid"], r["fid"], r["sample"]) for r in rows))
    hyps = []

    if len({r["t"][:3] for r in rows}) == 1 and _eligible(rows):
        hyps.append(
            (
                "strict",
                tuple(sorted({r["t"] for r in rows})),
                tuple(sorted({r["eid"] for r in rows})),
            )
        )

    parts = {}
    for r in rows:
        parts.setdefault((r["t"][0], r["t"][1]), []).append(r)

    ptuples, peids = [], []
    for key, g in sorted(parts.items()):
        if _eligible(g):
            ptuples.extend(
                (key[0], key[1], x["t"][2], x["t"][3]) for x in g
            )
            peids.extend(x["eid"] for x in g)

    peids_set = set(peids)
    selected = [r for r in rows if r["eid"] in peids_set]
    if ptuples and _eligible(selected):
        hyps.append(
            (
                "parts",
                tuple(sorted(set(ptuples))),
                tuple(sorted(peids_set)),
            )
        )

    cons = {}
    for r in rows:
        cons.setdefault(r["t"][3], []).append(r)

    ctuples, ceids = [], []
    for sig, g in sorted(cons.items()):
        if _eligible(g):
            ctuples.extend(
                (sig, x["t"][0], x["t"][1], x["t"][2]) for x in g
            )
            ceids.extend(x["eid"] for x in g)

    ceids_set = set(ceids)
    selected = [r for r in rows if r["eid"] in ceids_set]
    if ctuples and _eligible(selected):
        hyps.append(
            (
                "consumer",
                tuple(sorted(set(ctuples))),
                tuple(sorted(ceids_set)),
            )
        )

    _need(0 < len(hyps) <= 3 and len({h[0] for h in hyps}) == len(hyps))
    return _Trained((project, version, digest, binds, tuple(hyps)))


def _matches(h, cat, vis, pos, sig):
    kind, tuples, _ = h
    if kind in ("strict", "parts"):
        return (cat, vis, pos, sig) in tuples
    return (sig, cat, vis, pos) in tuples


def _infer_positions(h, cat, vis, sig):
    kind, tuples, _ = h
    if kind in ("strict", "parts"):
        return tuple(
            sorted(
                {
                    x[2]
                    for x in tuples
                    if x[0] == cat and x[1] == vis and x[3] == sig
                }
            )
        )
    return tuple(
        sorted(
            {
                x[3]
                for x in tuples
                if x[0] == sig and x[1] == cat and x[2] == vis
            }
        )
    )


def _bind_for(binds, eid):
    for b in binds:
        if b[0] == eid:
            return b
    return None


def _header(name, cat, desc, vis, pos):
    vals = ("v1", "insert", str(pos), vis, name, cat, desc)
    _need(
        all(
            type(v) is str
            and "\n" not in v
            and "\r" not in v
            and "|" not in v
            and all(32 <= ord(ch) < 127 for ch in v)
            for v in vals
        )
    )
    return ("|".join(vals)).encode("ascii")


def apply(store, capture, actor, source, fields, sig, digest, version=ADAPTER_VERSION):
    _need(type(store) is _Trained)
    state = store._state
    _need(type(state) is tuple and len(state) == 5)
    project, store_version, store_digest, binds, hyps = state
    _need(_id_ok(project))
    _need(type(store_version) is str and store_version == ADAPTER_VERSION)
    _need(type(store_digest) is bytes and len(store_digest) == 32)
    _need(type(binds) is tuple and len(binds) >= 3)
    _need(type(hyps) is tuple and 0 < len(hyps) <= 3)

    seen_binds = set()
    for b in binds:
        _bind_valid(b)
        _need(b[0] not in seen_binds)
        seen_binds.add(b[0])
        _need(b[2][0] == project)

    for h in hyps:
        _h_valid(h)
    _need(len({h[0] for h in hyps}) == len(hyps))

    _need(_id_ok(actor))
    _need(type(version) is str and version == ADAPTER_VERSION)
    _need(type(digest) is bytes and len(digest) == 32 and digest == store_digest)
    _need(version == store_version)
    _need(type(source) is bytes and len(source) <= 65536)
    _need(type(sig) is bool)

    name, cat, desc, vis, pos_in = _field_ok(fields, True)
    chosen = None
    inferred = False
    pos = pos_in

    if pos is None:
        for h in hyps:
            ps = _infer_positions(h, cat, vis, sig)
            if not ps:
                continue
            _need(len(ps) == 1)
            chosen = h
            pos = ps[0]
            inferred = True
            break
        _need(chosen is not None)
    else:
        for h in hyps:
            if _matches(h, cat, vis, pos, sig):
                chosen = h
                break
        _need(chosen is not None)

    _need(type(pos) is int and not isinstance(pos, bool) and 0 <= pos <= 256)
    _need(_matches(chosen, cat, vis, pos, sig))

    ev = tuple(sorted(set(chosen[2])))
    _need(len(ev) == len(chosen[2]) and len(ev) > 0)

    for eid in ev:
        b = _bind_for(binds, eid)
        _need(b is not None)
        _need(b[0] == eid)
        fid, sample = b[1], b[2]
        _need(_id_ok(fid))
        s = _rec(capture, actor, fid)
        _need(s == sample and s[0] == project)

    header = _header(name, cat, desc, vis, pos)
    outcome, body = register(source, name, cat, desc, vis, pos)
    _need(outcome in ("proposed", "unchanged", "abstain"))

    pos_source = "inferred" if inferred else "supplied"
    prov = {
        "version": version,
        "digest": digest,
        "kind": chosen[0],
        "evidence": ev,
        "project": project,
        "header": header,
        "position_source": pos_source,
        "position_inferred": inferred,
        "provenance": {
            "name": "supplied",
            "category": "supplied",
            "description": "supplied",
            "visibility": "supplied",
            "position": pos_source,
            "signal": "supplied",
        },
    }

    if outcome != "proposed":
        return outcome, None, prov

    _need(type(body) is bytes and b"\n" in body)
    return outcome, body, prov
