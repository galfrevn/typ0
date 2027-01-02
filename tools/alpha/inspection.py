"""Local terminal view for a reviewed delivered change page with a live observe grant."""

import contextlib
import hashlib
import json
import os
import re
import stat
import time
from tools.alpha import terminal
from tools.factory import protocol
from tools.factory.authority import Authority
from tools.factory.delivery import DeliveryStore
from tools.factory.policy import Grant, Limits, Scope, require
from tools.factory.snapshot import snapshot


def _need(condition):
    if not condition:
        raise ValueError("invalid reviews configuration")


def _hash(value):
    return type(value) is str and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def validate(cfg):
    _need(type(cfg) is dict and "reviews" in cfg)
    reviews = cfg["reviews"]
    _need(type(reviews) is dict)
    _need(set(reviews) == {"authority", "store", "owner", "epoch", "entries"})

    authority = reviews["authority"]
    store = reviews["store"]
    for value in (authority, store):
        _need(type(value) is str and value and os.path.isabs(value))
        _need(os.path.normpath(value) == value)
    _need(os.path.dirname(authority) != os.path.dirname(store))

    _need(protocol._id(reviews["owner"]))
    _need(protocol._positive(reviews["epoch"]))

    entries = reviews["entries"]
    _need(type(entries) is dict and 0 < len(entries) <= 32)
    for approval, entry in entries.items():
        _need(protocol._id(approval))
        _need(type(entry) is dict)
        _need(set(entry) == {
            "identity", "artifact_hash", "paths", "ignored",
            "grant_id", "valid_from", "expires_at"
        })

        identity = entry["identity"]
        _need(type(identity) is list and len(identity) == 10)
        _need(all(type(value) is str for value in identity))
        _need(all(protocol._id(value) for value in identity[:4]))
        _need(all(_hash(value) for value in identity[4:]))

        _need(_hash(entry["artifact_hash"]))
        _need(protocol._id(entry["grant_id"]))
        _need(protocol._uint(entry["valid_from"]))
        _need(protocol._positive(entry["expires_at"]))
        _need(entry["expires_at"] > entry["valid_from"])

        for key, lower, upper in (("paths", 1, 256), ("ignored", 0, 64)):
            values = entry[key]
            _need(type(values) is list and lower <= len(values) <= upper)
            _need(all(type(value) is str for value in values))
            _need(len(set(values)) == len(values))
            for value in values:
                _need(1 <= len(value) <= 512)
                _need(not os.path.isabs(value) and os.path.normpath(value) == value)
                _need(value not in (".", "..") and not value.startswith("../"))


def _files(cfg):
    authority, store = cfg["reviews"]["authority"], cfg["reviews"]["store"]
    uid = os.getuid()
    sts, dsts = [], []
    for p in (authority, store):
        _need(os.path.isabs(p))
        st = os.lstat(p)
        _need(stat.S_ISREG(st.st_mode))
        _need(stat.S_IMODE(st.st_mode) == 0o600)
        _need(st.st_uid == uid and st.st_nlink == 1)
        _need(os.path.realpath(p) == p)
        d = os.path.dirname(p)
        dst = os.lstat(d)
        _need(stat.S_ISDIR(dst.st_mode))
        _need(stat.S_IMODE(dst.st_mode) == 0o700 and dst.st_uid == uid)
        sts.append(st)
        dsts.append(dst)
    _need(os.path.dirname(authority) != os.path.dirname(store))
    _need((sts[0].st_dev, sts[0].st_ino) != (sts[1].st_dev, sts[1].st_ino))
    _need((dsts[0].st_dev, dsts[0].st_ino) != (dsts[1].st_dev, dsts[1].st_ino))
    _need(terminal._ancestors_safe((authority, store), {(cfg["dev"], cfg["ino"])}))
    root = cfg["service_root"]
    _need(os.path.commonpath((authority, root)) != root)
    return tuple((st.st_dev, st.st_ino) for st in sts + dsts)


def format_page(approval, page):
    h = page["artifact_hash"]
    p = f"/control:factory diff {approval}"
    lines = [
        f"File {page['index'] + 1}/{page['count']} {page['path']}",
        f"offset {page['offset']} before changed [{page['first_changed']},{page['before_end']}) "
        f"after changed [{page['first_changed']},{page['after_end']})",
        f"Before {page['before']}",
        f"After {page['after']}",
        f"Artifact {h}",
    ]
    if page["next_offset"] is not None:
        lines += [
            "More",
            f"{p} {page['index']} {page['next_offset']} {h}",
        ]
    if page["next_offset"] is not None and page["first_changed"] > page["next_offset"]:
        lines += [
            "Jump",
            f"{p} {page['index']} {page['first_changed']} {h}",
        ]
    if page["index"] + 1 < page["count"]:
        lines += [
            "Next file",
            f"{p} {page['index'] + 1} 0 {h}",
        ]
    text = " ".join(lines)
    _need(len(text) <= 2600 and len(json.dumps(text, ensure_ascii=True)) <= 4000)
    return text


def read(cfg, authorize, approval, index, offset, artifact, *, web=False):
    start = time.monotonic()
    role = authorize()
    _need(role in ("reader", "operator"))
    r = cfg["reviews"]
    ap = r["authority"]
    sp = r["store"]
    pins = _files(cfg)
    e = r["entries"].get(approval) if type(approval) is str else None
    _need(
        e is not None
        and type(index) is int
        and 0 <= index <= 255
        and type(offset) is int
        and 0 <= offset < 1048576
    )
    h = e["artifact_hash"]
    _need(
        (artifact is None and index == 0 and offset == 0)
        or (_hash(artifact) and artifact == h)
    )
    oid = hashlib.sha256(
        json.dumps(
            [
                "web-diff" if web else "diff",
                cfg["tenant"],
                approval,
                h,
                e["identity"],
                e["paths"],
                e["ignored"],
            ],
            ensure_ascii=True,
            separators=(",", ":"),
        ).encode("ascii")
    ).hexdigest()
    scope = Scope(
        cfg["project"],
        cfg["actor"],
        e["identity"][2],
        "observe",
        oid,
        1,
        "local",
    )
    limits = Limits(16777216, 5, 0, 0)
    grant = Grant(
        e["grant_id"],
        scope,
        r["epoch"],
        e["valid_from"],
        e["expires_at"],
        limits,
    )
    with Authority(ap, cfg["project"]).guard(
        r["owner"], r["epoch"], grant, scope, limits
    ):
        _need(authorize() == role)
        cfd = os.open(
            cfg["cwd"],
            os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
        )
        try:
            st = os.fstat(cfd)
            _need(st.st_dev == cfg["dev"] and st.st_ino == cfg["ino"])
            base = snapshot(
                cfd,
                e["paths"],
                permitted=frozenset(e["paths"]),
                ignored=frozenset(e["ignored"]),
            )
        finally:
            os.close(cfd)
        page = DeliveryStore(sp, cfg["project"]).inspect_change(
            base,
            approval_id=approval,
            identity=tuple(e["identity"]),
            guard=contextlib.nullcontext(cfg["actor"]),
            index=index,
            offset=offset,
            expected_artifact_hash=h,
        )
        _need(page is not None and page.get("artifact_hash") == h)
        text = page if web else format_page(approval, page)
        _need(pins == _files(cfg))
        _need(authorize() == role)
        require(
            grant,
            scope,
            epoch=r["epoch"],
            now=int(time.time()),
            revoked=False,
            limits=limits,
        )
        _need(time.monotonic() - start <= 5)
    return text
