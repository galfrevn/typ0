from typing import NamedTuple

from tools.factory.protocol import _id
from tools.factory.scenarios import _parse


def _vis(v):
    if isinstance(v, bytes):
        return v
    if isinstance(v, str):
        try:
            return v.encode("ascii")
        except UnicodeEncodeError:
            return None
    return None


def _diff_rows(br, ar):
    if len(ar) != len(br) + 1:
        return None
    for pos in range(len(br)):
        if ar[pos] != br[pos]:
            if ar[pos + 1:] != br[pos:]:
                return None
            return pos
    return len(br)


def _diff_menu(bm, am):
    if len(am) != len(bm) + 1:
        return None
    for pos in range(len(bm)):
        if am[pos] != bm[pos]:
            if am[pos + 1:] != bm[pos:]:
                return None
            return pos, am[pos]
    return len(bm), am[len(bm)]


class Rule(NamedTuple):
    fact_id: str
    actor: str
    project: str
    contract_version: str

    def review(self):
        return "Warn when a new public command is missing from the menu."

    def check(self, capture, contract_version, before, after, visibility, *, authorize):
        try:
            if not isinstance(contract_version, str) or not contract_version or not _id(contract_version):
                return None
            if contract_version != self.contract_version:
                return None
            if getattr(capture, "project_id", None) != self.project:
                return None
            info = capture.get(self.fact_id, self.actor)
            if info.get("id") != self.fact_id:
                return None
            if info.get("actor") != self.actor:
                return None
            if info.get("kind") != "corrected":
                return None
            if _vis(visibility) != b"public":
                return None
            pb = _parse(before)
            pa = _parse(after)
            if pb is None or pa is None:
                return None
            if pb[0] != pa[0] or pb[1] != pa[1]:
                return None
            br, bm = pb[2], pb[3]
            ar, am = pa[2], pa[3]
            if len(ar) != len(br) + 1:
                return None
            pos = _diff_rows(br, ar)
            if pos is None or ar[pos][1] != b"":
                return None
            expected = [i + (1 if i >= pos else 0) for i in bm]
            if expected != am:
                return None
            if authorize('warn', self.fact_id, self.actor, self.project, self.contract_version) is not True:
                return None
            return "Public command added without a menu entry. Line %d." % (
                pa[0].count(b"\n") + pos + 2
            )
        except Exception:
            return None


def build(capture, fact_id, actor, before, after, visibility, contract_version):
    try:
        if not isinstance(contract_version, str) or not contract_version or not _id(contract_version):
            return None
        info = capture.get(fact_id, actor)
        if info.get("id") != fact_id:
            return None
        if info.get("actor") != actor:
            return None
        if info.get("kind") != "corrected":
            return None
        project = getattr(capture, "project_id", None)
        if not isinstance(project, str) or not project:
            return None
        pb = _parse(before)
        pa = _parse(after)
        if pb is None or pa is None:
            return None
        if pb[0] != pa[0] or pb[1] != pa[1]:
            return None
        br, bm = pb[2], pb[3]
        ar, am = pa[2], pa[3]
        if ar != br or len(am) != len(bm) + 1:
            return None
        diff = _diff_menu(bm, am)
        if diff is None:
            return None
        pos, restored = diff
        if not (0 <= restored < len(ar)):
            return None
        if ar[restored][1] != b"":
            return None
        if _vis(visibility) != b"public":
            return None
        return Rule(fact_id, actor, project, contract_version)
    except Exception:
        return None
