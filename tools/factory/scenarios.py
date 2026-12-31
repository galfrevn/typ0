import re

MAX_BYTES = 65536
MAX_ROWS = 256
M1 = b"[commands]\n"
M2 = b"[menu]\n"
M3 = b"[end]\n"
NAME_RE = re.compile(rb"[a-z][a-z0-9_-]{0,30}")
DESC_RE = re.compile(rb"[\x20-\x7b\x7d-\x7e]{1,80}")
INT_RE = re.compile(rb"(?:0|[1-9][0-9]{0,2})")


def _mark(src, marker):
    if src.count(marker) != 1:
        return None
    i = src.find(marker)
    if i < 0 or (i > 0 and src[i - 1] != 10):
        return None
    return i


def _rows(body):
    if not body:
        return []
    if not body.endswith(b"\n"):
        return None
    lines = body[:-1].split(b"\n")
    if len(lines) > MAX_ROWS:
        return None
    rows = []
    seen = set()
    for line in lines:
        parts = line.split(b"|")
        if len(parts) != 4:
            return None
        name, alias, category, desc = parts
        if not NAME_RE.fullmatch(name):
            return None
        if alias and not NAME_RE.fullmatch(alias):
            return None
        if category not in (b"basic", b"advanced"):
            return None
        if not DESC_RE.fullmatch(desc):
            return None
        if name in seen:
            return None
        seen.add(name)
        if alias:
            if alias in seen:
                return None
            seen.add(alias)
        rows.append((name, alias, category, desc))
    return rows


def _menu(body, row_count):
    if not body:
        return []
    if not body.endswith(b"\n"):
        return None
    lines = body[:-1].split(b"\n")
    if len(lines) > MAX_ROWS:
        return None
    out = []
    prev = -1
    for line in lines:
        if not INT_RE.fullmatch(line):
            return None
        value = int(line)
        if value <= prev or value >= row_count:
            return None
        prev = value
        out.append(value)
    return out


def _parse(src):
    if not isinstance(src, bytes) or len(src) > MAX_BYTES:
        return None
    i1 = _mark(src, M1)
    i2 = _mark(src, M2)
    i3 = _mark(src, M3)
    if i1 is None or i2 is None or i3 is None:
        return None
    if not (i1 < i2 < i3):
        return None
    rows = _rows(src[i1 + len(M1):i2])
    if rows is None:
        return None
    menu = _menu(src[i2 + len(M2):i3], len(rows))
    if menu is None:
        return None
    return src[:i1], src[i3 + len(M3):], rows, menu


def _ascii(value):
    if isinstance(value, bytes):
        return value
    if isinstance(value, str):
        return value.encode("ascii")
    return None


def check(before, after, name, category, description, visibility, position, *,
          protected_before, protected_after):
    try:
        if type(protected_before) is not bytes or type(protected_after) is not bytes:
            return False
        if len(protected_before) != 32 or protected_before != protected_after:
            return False
        if type(position) is not int:
            return False
        name = _ascii(name)
        category = _ascii(category)
        description = _ascii(description)
        visibility = _ascii(visibility)
        if name is None or category is None or description is None or visibility is None:
            return False
        if not NAME_RE.fullmatch(name):
            return False
        if category not in (b"basic", b"advanced"):
            return False
        if not DESC_RE.fullmatch(description):
            return False
        if visibility not in (b"public", b"internal"):
            return False
        pb = _parse(before)
        pa = _parse(after)
        if pb is None or pa is None:
            return False
        if pb[0] != pa[0] or pb[1] != pa[1]:
            return False
        br, bm = pb[2], pb[3]
        ar, am = pa[2], pa[3]
        if len(ar) != len(br) + 1 or len(ar) > MAX_ROWS:
            return False
        if not (0 <= position <= len(br)):
            return False
        if ar[position] != (name, b"", category, description):
            return False
        if ar[:position] + ar[position + 1:] != br:
            return False
        expected = [i + (1 if i >= position else 0) for i in bm]
        if visibility == b"public":
            expected.append(position)
            expected.sort()
        if expected != am:
            return False
        return True
    except Exception:
        return False
