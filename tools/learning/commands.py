"""Registered bytes: prefix, [commands], rows name|alias|category|description, [menu], zero-based menu indices, [end], suffix."""
import re

_TOK = re.compile(r"[a-z][a-z0-9_-]{0,30}")
_DESC = re.compile(r"[ -~]{1,80}")
_MARKS = (b"[commands]\n", b"[menu]\n", b"[end]\n")


def _valid_token(value):
    return type(value) is str and _TOK.fullmatch(value) is not None


def _valid_desc(value):
    return type(value) is str and _DESC.fullmatch(value) is not None and "|" not in value


def _split_markers(data):
    if any(data.count(marker) != 1 for marker in _MARKS):
        return None
    positions = []
    for marker in _MARKS:
        idx = data.find(marker)
        if idx < 0 or (idx > 0 and data[idx - 1] != 10):
            return None
        positions.append(idx)
    if not (positions[0] < positions[1] < positions[2]):
        return None
    prefix = data[:positions[0]]
    rows = data[positions[0] + len(_MARKS[0]):positions[1]]
    menu = data[positions[1] + len(_MARKS[1]):positions[2]]
    suffix = data[positions[2] + len(_MARKS[2]):]
    return prefix, rows, menu, suffix


def _parse_rows(block):
    if block == b"":
        return []
    if not block.endswith(b"\n"):
        return None
    lines = block[:-1].split(b"\n")
    rows = []
    seen = set()
    for line in lines:
        if line == b"":
            return None
        parts = line.split(b"|")
        if len(parts) != 4:
            return None
        try:
            name, alias, category, description = (part.decode("ascii") for part in parts)
        except UnicodeDecodeError:
            return None
        if not _valid_token(name):
            return None
        if alias != "" and not _valid_token(alias):
            return None
        if category not in ("basic", "advanced"):
            return None
        if not _valid_desc(description):
            return None
        if name in seen:
            return None
        seen.add(name)
        if alias != "":
            if alias in seen:
                return None
            seen.add(alias)
        rows.append((name, alias, category, description, line))
    if len(rows) > 256:
        return None
    return rows


def _parse_menu(block, row_count):
    if block == b"":
        return []
    if not block.endswith(b"\n"):
        return None
    lines = block[:-1].split(b"\n")
    indices = []
    previous = -1
    for line in lines:
        if line == b"":
            return None
        try:
            text = line.decode("ascii")
        except UnicodeDecodeError:
            return None
        if not text.isdigit() or len(text) > 3:
            return None
        if len(text) > 1 and text[0] == "0":
            return None
        idx = int(text)
        if idx <= previous or idx >= row_count:
            return None
        previous = idx
        indices.append(idx)
    return indices


def register(source, name, category, description, visibility, position):
    if type(source) is not bytes or len(source) > 65536:
        return ("abstain", None)
    if not _valid_token(name) or category not in ("basic", "advanced"):
        return ("abstain", None)
    if not _valid_desc(description) or visibility not in ("public", "internal"):
        return ("abstain", None)
    if type(position) is not int:
        return ("abstain", None)

    split = _split_markers(source)
    if split is None:
        return ("abstain", None)
    prefix, rows_block, menu_block, suffix = split

    rows = _parse_rows(rows_block)
    if rows is None or position < 0 or position > len(rows):
        return ("abstain", None)

    menu = _parse_menu(menu_block, len(rows))
    if menu is None:
        return ("abstain", None)

    if position < len(rows):
        r_name, r_alias, r_cat, r_desc, _ = rows[position]
        current_vis = "public" if position in menu else "internal"
        if (
            r_name == name
            and r_alias == ""
            and r_cat == category
            and r_desc == description
            and current_vis == visibility
        ):
            return ("unchanged", None)

    for r_name, r_alias, _, _, _ in rows:
        if r_name == name or r_alias == name:
            return ("abstain", None)

    if len(rows) >= 256:
        return ("abstain", None)

    new_line = f"{name}||{category}|{description}".encode("ascii")
    insert_at = position
    new_rows = [row[4] for row in rows]
    new_rows.insert(insert_at, new_line)

    new_menu = [idx + 1 if idx >= insert_at else idx for idx in menu]
    if visibility == "public":
        new_menu.append(insert_at)
        new_menu.sort()

    rows_out = b"".join(line + b"\n" for line in new_rows) if new_rows else b""
    menu_out = b"".join(f"{i}\n".encode("ascii") for i in new_menu)

    result = (
        prefix
        + b"[commands]\n"
        + rows_out
        + b"[menu]\n"
        + menu_out
        + b"[end]\n"
        + suffix
    )
    if len(result) > 65536 or _split_markers(result) is None:
        return ("abstain", None)
    return ("proposed", result)
