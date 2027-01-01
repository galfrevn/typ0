"""Registered bytes: prefix, [commands], rows name|alias|category|description, [menu], zero-based menu indices, [end], suffix."""
import re


_TOK = re.compile(r"[a-z][a-z0-9_-]{0,30}")
_DESC = re.compile(r"[ -~]{1,80}")
_ROW = re.compile(
    rb"([a-z][a-z0-9_-]{0,30})\|([a-z][a-z0-9_-]{0,30})?\|"
    rb"(?:basic|advanced)\|[\x20-\x7b\x7d-\x7e]{1,80}\n"
)
_MARKS = (b"[commands]\n", b"[menu]\n", b"[end]\n")


def _valid_token(value):
    return type(value) is str and _TOK.fullmatch(value) is not None


def _valid_desc(value):
    return (
        type(value) is str
        and _DESC.fullmatch(value) is not None
        and "|" not in value
    )


def _marker_positions(data):
    pos = []
    for m in _MARKS:
        idx = data.find(m)
        if idx < 0 or data.find(m, idx + 1) >= 0:
            return None
        if idx > 0 and data[idx - 1] != 10:
            return None
        pos.append(idx)
    if not (pos[0] < pos[1] < pos[2]):
        return None
    return pos


def _parse_rows(data, start, end, position, target):
    seen = set()
    count = 0
    offset = None
    pos = start
    while pos < end:
        m = _ROW.match(data, pos, end)
        if not m:
            return None
        row_name = m.group(1)
        alias_b = m.group(2) or b""
        if row_name in seen:
            return None
        seen.add(row_name)
        if alias_b:
            if alias_b in seen:
                return None
            seen.add(alias_b)
        if count == position:
            offset = m.start()
        count += 1
        if count > 256:
            return None
        pos = m.end()
    if position > count:
        return None
    if position == count:
        offset = end
    return target in seen, count, offset


def _parse_menu(data, start, end, row_count, position):
    indices = []
    prev = -1
    pos = start
    split_abs = end
    split_idx = None
    while pos < end:
        nl = data.find(b"\n", pos, end)
        if nl < 0:
            return None
        length = nl - pos
        if length == 0 or length > 3:
            return None
        line = data[pos:nl]
        if length > 1 and line[0] == 48:
            return None
        if not line.isdigit():
            return None
        idx = int(line)
        if idx <= prev or idx >= row_count:
            return None
        prev = idx
        if split_idx is None and idx >= position:
            split_abs = pos
            split_idx = len(indices)
        indices.append(idx)
        pos = nl + 1
    if split_idx is None:
        split_idx = len(indices)
    return indices, split_abs, split_idx


def register(source, name, category, description, visibility, position):
    if type(source) is not bytes or len(source) > 65536:
        return ("abstain", None)
    if not _valid_token(name):
        return ("abstain", None)
    if type(category) is not str or category not in ("basic", "advanced"):
        return ("abstain", None)
    if not _valid_desc(description):
        return ("abstain", None)
    if type(visibility) is not str or visibility not in ("public", "internal"):
        return ("abstain", None)
    if type(position) is not int or position < 0:
        return ("abstain", None)
    positions = _marker_positions(source)
    if positions is None:
        return ("abstain", None)
    p0, p1, p2 = positions
    rows_start = p0 + len(_MARKS[0])
    rows_end = p1
    menu_start = p1 + len(_MARKS[1])
    menu_end = p2
    name_b = name.encode("ascii")
    parsed = _parse_rows(source, rows_start, rows_end, position, name_b)
    if parsed is None:
        return ("abstain", None)
    collide, row_count, insert_abs = parsed
    parsed_menu = _parse_menu(source, menu_start, menu_end, row_count, position)
    if parsed_menu is None:
        return ("abstain", None)
    menu, split_abs, split_idx = parsed_menu
    new_line = f"{name}||{category}|{description}\n".encode("ascii")
    if position < row_count and source.startswith(new_line, insert_abs):
        current_vis = "public" if position in menu else "internal"
        if current_vis == visibility:
            return ("unchanged", None)
    if collide:
        return ("abstain", None)
    if new_line.endswith(_MARKS):
        return ("abstain", None)
    if row_count >= 256:
        return ("abstain", None)
    tail = []
    if visibility == "public":
        tail.append(f"{position}\n".encode("ascii"))
    tail.extend(f"{menu[i] + 1}\n".encode("ascii") for i in range(split_idx, len(menu)))
    menu_tail = b"".join(tail)
    rv = memoryview(source)
    result = b"".join((rv[:insert_abs], new_line, rv[insert_abs:split_abs], menu_tail, rv[p2:]))
    if len(result) > 65536:
        return ("abstain", None)
    return ("proposed", result)
