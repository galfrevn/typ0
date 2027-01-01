import json
import math
import re

_ERROR = "Invalid JSON"
_MAX_DEPTH = 64
_MAX_INT_DIGITS = 309

_TOKENS = re.compile(rb'\\[\s\S]|["{}\[\]]')


def _reject_constant(_value):
    raise ValueError(_ERROR)


def _parse_int(token):
    if len(token) - (token[0] == "-") > _MAX_INT_DIGITS:
        raise ValueError(_ERROR)
    return int(token)


def _parse_float(token):
    value = float(token)
    if not math.isfinite(value):
        raise ValueError(_ERROR)
    return value


def _pairs(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(_ERROR)
        obj[key] = value
    return obj


_DECODER = json.JSONDecoder(
    parse_int=_parse_int,
    parse_float=_parse_float,
    parse_constant=_reject_constant,
    object_pairs_hook=_pairs,
)


def _check_depth(raw):
    depth = 0
    in_string = False
    for match in _TOKENS.finditer(raw):
        b = match.group()[0]
        if b == 0x22:
            in_string = not in_string
        elif b == 0x5C:
            continue
        elif in_string:
            continue
        elif b == 0x7B or b == 0x5B:
            depth += 1
            if depth > _MAX_DEPTH:
                raise ValueError(_ERROR)
        else:
            depth -= 1


def loads(raw):
    if type(raw) is not bytes:
        raise ValueError(_ERROR)
    if raw.count(b"{") + raw.count(b"[") > _MAX_DEPTH:
        _check_depth(raw)
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise ValueError(_ERROR) from None
    try:
        return _DECODER.decode(text)
    except (ValueError, RecursionError):
        raise ValueError(_ERROR) from None
