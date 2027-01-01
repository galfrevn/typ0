"""Both projects are authored synthetic development only, with no grant."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any, Callable, Dict, Optional, Tuple

_MAX_INPUT_BYTES = 64 * 1024
_MAX_JSON_DEPTH = 32
_MAX_NUMBER_CHARS = 64
_MAX_GENERATED_CASES = 16

class _ManualDuplicate(Exception):
    pass


class _GeneratorDuplicate(Exception):
    pass


class _PathologicalJSON(Exception):
    pass


@dataclass(frozen=True)
class TransformResult:
    status: str
    data: bytes


@dataclass(frozen=True)
class Case:
    name: str
    kind: str
    input: bytes
    args: Tuple[Any, ...]
    expected_status: str
    expected_data: bytes


@dataclass(frozen=True)
class Project:
    name: str
    manual: Callable[..., TransformResult]
    generator: Callable[..., TransformResult]
    cases: Tuple[Case, ...]
    generate: Callable[[bytes, int], Tuple[Case, ...]]


@dataclass(frozen=True)
class Measurement:
    project: str
    total: int
    equal: int
    mismatches: Tuple[Tuple[str, str, str], ...]
    manual_status: Dict[str, int]
    generator_status: Dict[str, int]


def _line_text(line: bytes) -> bytes:
    return line.rstrip(b"\r\n").strip()


def _is_any_section_header(line: bytes) -> bool:
    text = _line_text(line)
    return len(text) >= 2 and text.startswith(b"[") and text.endswith(b"]")


def _is_commands_header(line: bytes) -> bool:
    return _line_text(line) == b"[commands]"


def _valid_ini_identifier(name: bytes) -> bool:
    if not name:
        return False
    first = name[0]
    if not ((65 <= first <= 90) or (97 <= first <= 122) or first == 95):
        return False
    for byte in name[1:]:
        if not (
            (65 <= byte <= 90)
            or (97 <= byte <= 122)
            or (48 <= byte <= 57)
            or byte == 95
        ):
            return False
    return True


def _valid_ini_value(value: bytes) -> bool:
    if value.strip() != value:
        return False
    return all(byte >= 0x20 and byte != 0x7f for byte in value)


def _valid_ini_comment(line: bytes) -> bool:
    return all(byte >= 0x20 and byte != 0x7f for byte in line.rstrip(b"\r\n"))


def _validate_ini_lines(lines: Any) -> bool:
    for line in lines:
        stripped = line.rstrip(b"\r\n")
        text = stripped.strip()
        if not text:
            continue
        if text.startswith((b";", b"#")):
            if not _valid_ini_comment(stripped):
                return False
            continue
        if _is_any_section_header(line):
            continue
        if b"=" not in stripped:
            return False
        key, _ = stripped.split(b"=", 1)
        if not _valid_ini_identifier(key.strip()):
            return False
    return True


def _input_too_large(data: bytes) -> bool:
    return len(data) > _MAX_INPUT_BYTES


def manual_ini_add(data: bytes, name: bytes, value: bytes) -> TransformResult:
    if _input_too_large(data):
        return TransformResult("malformed", data)
    if not _valid_ini_identifier(name) or not _valid_ini_value(value):
        return TransformResult("malformed", data)

    lines = data.splitlines(keepends=True)
    if not _validate_ini_lines(lines):
        return TransformResult("malformed", data)
    commands = [i for i, line in enumerate(lines) if _is_commands_header(line)]
    if len(commands) != 1:
        return TransformResult("malformed", data)

    header = commands[0]
    end = len(lines)
    for index in range(header + 1, len(lines)):
        if _is_any_section_header(lines[index]):
            end = index
            break

    found = []
    for index in range(header + 1, end):
        stripped = lines[index].rstrip(b"\r\n")
        text = stripped.strip()
        if not text or text.startswith((b";", b"#")):
            continue
        if b"=" not in stripped:
            return TransformResult("malformed", data)
        key, existing_value = stripped.split(b"=", 1)
        key = key.strip()
        if not _valid_ini_identifier(key):
            return TransformResult("malformed", data)
        if key == name:
            found.append(existing_value.strip())

    if len(found) > 1:
        return TransformResult("malformed", data)
    if len(found) == 1:
        if found[0] == value:
            return TransformResult("noop", data)
        return TransformResult("conflict", data)

    new_line = name + b" = " + value + b"\n"
    if end == len(lines) and lines and not lines[-1].endswith((b"\n", b"\r")):
        output_lines = lines[:end] + [b"\n", new_line]
    else:
        output_lines = lines[:end] + [new_line] + lines[end:]
    return TransformResult("ok", b"".join(output_lines))


def generator_ini_add(data: bytes, name: bytes, value: bytes) -> TransformResult:
    if _input_too_large(data):
        return TransformResult("malformed", data)
    if not _valid_ini_identifier(name) or not _valid_ini_value(value):
        return TransformResult("malformed", data)

    lines = data.splitlines(keepends=True)
    if not _validate_ini_lines(lines):
        return TransformResult("malformed", data)
    commands = []
    for index, line in enumerate(lines):
        if _is_commands_header(line):
            commands.append(index)
    if len(commands) != 1:
        return TransformResult("malformed", data)

    start = commands[0] + 1
    stop = start
    while stop < len(lines) and not _is_any_section_header(lines[stop]):
        stop += 1

    matches = []
    for index in range(start, stop):
        line = lines[index].rstrip(b"\r\n")
        text = line.strip()
        if not text or text.startswith((b";", b"#")):
            continue
        if b"=" not in line:
            return TransformResult("malformed", data)
        key, existing_value = line.split(b"=", 1)
        key = key.strip()
        if not _valid_ini_identifier(key):
            return TransformResult("malformed", data)
        if key == name:
            matches.append(existing_value.strip())

    if len(matches) > 1:
        return TransformResult("malformed", data)
    if len(matches) == 1:
        if matches[0] == value:
            return TransformResult("noop", data)
        return TransformResult("conflict", data)

    new_line = name + b" = " + value + b"\n"
    output = list(lines)
    if stop == len(output) and output and not output[-1].endswith((b"\n", b"\r")):
        output.append(b"\n")
        output.append(new_line)
    else:
        output.insert(stop, new_line)
    return TransformResult("ok", b"".join(output))


def _manual_pairs_hook(pairs: Tuple[Tuple[str, Any], ...]) -> Dict[str, Any]:
    result: Dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise _ManualDuplicate(key)
        result[key] = value
    return result


def _generator_pairs_hook(pairs: Tuple[Tuple[str, Any], ...]) -> Dict[str, Any]:
    result: Dict[str, Any] = {}
    seen = set()
    for key, value in pairs:
        if key in seen:
            raise _GeneratorDuplicate(key)
        seen.add(key)
        result[key] = value
    return result


def _json_parse_int(text: str) -> int:
    digits = text[1:] if text.startswith("-") else text
    if len(digits) > _MAX_NUMBER_CHARS:
        raise _PathologicalJSON("integer too large")
    return int(text)


def _json_parse_float(text: str) -> float:
    if len(text) > _MAX_NUMBER_CHARS:
        raise _PathologicalJSON("float too large")
    value = float(text)
    if value != value or value == float("inf") or value == float("-inf"):
        raise _PathologicalJSON("non-finite number")
    return value


def _json_parse_constant(text: str) -> Any:
    raise _PathologicalJSON("non-finite number")


def _json_depth_exceeds(value: Any, limit: int) -> bool:
    stack = [(value, 1)]
    while stack:
        current, depth = stack.pop()
        if depth > limit:
            return True
        if isinstance(current, dict):
            for child in current.values():
                if isinstance(child, (dict, list)):
                    stack.append((child, depth + 1))
        elif isinstance(current, list):
            for child in current:
                if isinstance(child, (dict, list)):
                    stack.append((child, depth + 1))
    return False


def _parse_json(data: bytes, pairs_hook: Callable[..., Dict[str, Any]]) -> Optional[Any]:
    try:
        text = data.decode("utf-8")
        obj = json.loads(
            text,
            object_pairs_hook=pairs_hook,
            parse_int=_json_parse_int,
            parse_float=_json_parse_float,
            parse_constant=_json_parse_constant,
        )
    except (
        UnicodeDecodeError,
        json.JSONDecodeError,
        _ManualDuplicate,
        _GeneratorDuplicate,
        _PathologicalJSON,
        RecursionError,
    ):
        return None
    if _json_depth_exceeds(obj, _MAX_JSON_DEPTH):
        return None
    return obj


def _manual_parse_json(data: bytes) -> Optional[Any]:
    return _parse_json(data, _manual_pairs_hook)


def _generator_parse_json(data: bytes) -> Optional[Any]:
    return _parse_json(data, _generator_pairs_hook)


def manual_json_migrate(data: bytes) -> TransformResult:
    if _input_too_large(data):
        return TransformResult("malformed", data)
    obj = _manual_parse_json(data)
    if not isinstance(obj, dict):
        return TransformResult("malformed", data)
    if "schema_version" not in obj:
        return TransformResult("malformed", data)
    version = obj["schema_version"]
    if type(version) is not int:
        return TransformResult("malformed", data)

    adapter = obj.get("adapter")
    keys = obj.get("keys")
    if not isinstance(adapter, dict) or not isinstance(keys, list):
        return TransformResult("malformed", data)

    if version == 2:
        seen = set()
        for item in keys:
            if not isinstance(item, dict):
                return TransformResult("malformed", data)
            if "id" not in item or "key_id" in item:
                return TransformResult("malformed", data)
            key_id = item["id"]
            if not isinstance(key_id, str) or not key_id:
                return TransformResult("malformed", data)
            if key_id in seen:
                return TransformResult("conflict", data)
            seen.add(key_id)
        return TransformResult("noop", data)

    if version != 1:
        return TransformResult("malformed", data)

    seen = set()
    migrated_keys = []
    for item in keys:
        if not isinstance(item, dict):
            return TransformResult("malformed", data)
        if "key_id" not in item:
            return TransformResult("malformed", data)
        if "id" in item:
            return TransformResult("conflict", data)
        key_id = item["key_id"]
        if not isinstance(key_id, str) or not key_id:
            return TransformResult("malformed", data)
        if key_id in seen:
            return TransformResult("conflict", data)
        seen.add(key_id)

        migrated: Dict[str, Any] = {}
        for key, value in item.items():
            if key == "key_id":
                migrated["id"] = value
            else:
                migrated[key] = value
        if "origin" not in migrated:
            migrated["origin"] = "legacy"
        migrated_keys.append(migrated)

    output_obj: Dict[str, Any] = {}
    for key, value in obj.items():
        if key == "schema_version":
            output_obj[key] = 2
        elif key == "keys":
            output_obj[key] = migrated_keys
        else:
            output_obj[key] = value

    output = json.dumps(output_obj, indent=2, ensure_ascii=False) + "\n"
    return TransformResult("ok", output.encode("utf-8"))


def generator_json_migrate(data: bytes) -> TransformResult:
    if _input_too_large(data):
        return TransformResult("malformed", data)
    obj = _generator_parse_json(data)
    if not isinstance(obj, dict):
        return TransformResult("malformed", data)
    if "schema_version" not in obj:
        return TransformResult("malformed", data)
    version = obj["schema_version"]
    if type(version) is not int:
        return TransformResult("malformed", data)

    adapter = obj.get("adapter")
    keys = obj.get("keys")
    if not isinstance(adapter, dict) or not isinstance(keys, list):
        return TransformResult("malformed", data)

    if version == 2:
        ids = set()
        for item in keys:
            if not isinstance(item, dict):
                return TransformResult("malformed", data)
            if "id" not in item or "key_id" in item:
                return TransformResult("malformed", data)
            key_id = item["id"]
            if not isinstance(key_id, str) or not key_id:
                return TransformResult("malformed", data)
            if key_id in ids:
                return TransformResult("conflict", data)
            ids.add(key_id)
        return TransformResult("noop", data)

    if version != 1:
        return TransformResult("malformed", data)

    ids = set()
    new_keys = []
    for item in keys:
        if not isinstance(item, dict):
            return TransformResult("malformed", data)
        if "key_id" not in item:
            return TransformResult("malformed", data)
        if "id" in item:
            return TransformResult("conflict", data)
        key_id = item["key_id"]
        if not isinstance(key_id, str) or not key_id:
            return TransformResult("malformed", data)
        if key_id in ids:
            return TransformResult("conflict", data)
        ids.add(key_id)

        pairs = []
        has_origin = False
        for key, value in item.items():
            if key == "key_id":
                pairs.append(("id", value))
            else:
                if key == "origin":
                    has_origin = True
                pairs.append((key, value))
        if not has_origin:
            pairs.append(("origin", "legacy"))
        new_keys.append(dict(pairs))

    rebuilt: Dict[str, Any] = {}
    for key, value in obj.items():
        if key == "schema_version":
            rebuilt[key] = 2
        elif key == "keys":
            rebuilt[key] = new_keys
        else:
            rebuilt[key] = value

    output = json.dumps(rebuilt, indent=2, ensure_ascii=False) + "\n"
    return TransformResult("ok", output.encode("utf-8"))


def generate_ini_cases(seed: bytes, limit: int = 8) -> Tuple[Case, ...]:
    count = max(0, min(int(limit), _MAX_GENERATED_CASES))
    cases = []
    for index in range(count):
        digest = hashlib.sha256(seed + b"ini-command-" + index.to_bytes(4, "big")).hexdigest()
        name = ("cmd_" + digest[:10]).encode("ascii")
        value = ("route_" + digest[10:20]).encode("ascii")
        owner = ("owner_" + digest[20:26]).encode("ascii")
        existing = ("keep_" + digest[26:32]).encode("ascii")
        source = b"[meta]\nowner = " + owner + b"\n\n[commands]\n" + existing + b" = idle\n"
        expected = source + name + b" = " + value + b"\n"
        cases.append(Case(
            name="generated_ini_" + str(index),
            kind="positive",
            input=source,
            args=(name, value),
            expected_status="ok",
            expected_data=expected,
        ))
    return tuple(cases)


def generate_json_cases(seed: bytes, limit: int = 8) -> Tuple[Case, ...]:
    count = max(0, min(int(limit), _MAX_GENERATED_CASES))
    cases = []
    for index in range(count):
        digest = hashlib.sha256(seed + b"json-adapter-" + index.to_bytes(4, "big")).hexdigest()
        adapter_name = "adapter_" + digest[:8]
        key_id = "key_" + digest[8:18]
        material = "mat_" + digest[18:28]
        note = "keep_" + digest[28:32]
        source_obj = {
            "schema_version": 1,
            "adapter": {"name": adapter_name, "mode": "edge"},
            "keys": [{"key_id": key_id, "purpose": "sign", "material": material}],
            "note": note,
        }
        expected_obj = {
            "schema_version": 2,
            "adapter": {"name": adapter_name, "mode": "edge"},
            "keys": [{"id": key_id, "purpose": "sign", "material": material, "origin": "legacy"}],
            "note": note,
        }
        source = (json.dumps(source_obj, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
        expected = (json.dumps(expected_obj, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
        cases.append(Case(
            name="generated_json_" + str(index),
            kind="positive",
            input=source,
            args=(),
            expected_status="ok",
            expected_data=expected,
        ))
    return tuple(cases)


INI_POSITIVE = (
    b"[meta]\n"
    b"owner = alpha\n"
    b"\n"
    b"[commands]\n"
    b"status = idle\n"
)
INI_POSITIVE_EXPECTED = (
    b"[meta]\n"
    b"owner = alpha\n"
    b"\n"
    b"[commands]\n"
    b"status = idle\n"
    b"dispatch = run\n"
)

INI_NEW_POSITIVE = (
    b"[other]\n"
    b"x = y\n"
    b"[commands]\n"
    b"keep = 1"
)
INI_NEW_EXPECTED = (
    b"[other]\n"
    b"x = y\n"
    b"[commands]\n"
    b"keep = 1\n"
    b"fresh_command_9d2 = go_2026\n"
)

INI_CONFLICT = b"[meta]\nowner = alpha\n[commands]\ndispatch = old\n"
INI_NOOP = b"[meta]\nowner = alpha\n[commands]\ndispatch = run\n"
INI_MALFORMED_MISSING = b"[meta]\nowner = alpha\n"
INI_MALFORMED_DUPLICATE_SECTION = b"[commands]\na = b\n[commands]\n"
INI_MALFORMED_DUPLICATE_KEY = b"[commands]\ndispatch = run\ndispatch = run\n"

PROJECT1_CASES = (
    Case(
        name="ini_positive_add",
        kind="positive",
        input=INI_POSITIVE,
        args=(b"dispatch", b"run"),
        expected_status="ok",
        expected_data=INI_POSITIVE_EXPECTED,
    ),
    Case(
        name="ini_positive_new_value",
        kind="positive",
        input=INI_NEW_POSITIVE,
        args=(b"fresh_command_9d2", b"go_2026"),
        expected_status="ok",
        expected_data=INI_NEW_EXPECTED,
    ),
    Case(
        name="ini_conflict_existing_name",
        kind="conflict",
        input=INI_CONFLICT,
        args=(b"dispatch", b"new"),
        expected_status="conflict",
        expected_data=INI_CONFLICT,
    ),
    Case(
        name="ini_noop_same_value",
        kind="noop",
        input=INI_NOOP,
        args=(b"dispatch", b"run"),
        expected_status="noop",
        expected_data=INI_NOOP,
    ),
    Case(
        name="ini_malformed_missing_section",
        kind="malformed",
        input=INI_MALFORMED_MISSING,
        args=(b"dispatch", b"run"),
        expected_status="malformed",
        expected_data=INI_MALFORMED_MISSING,
    ),
    Case(
        name="ini_malformed_duplicate_section",
        kind="malformed",
        input=INI_MALFORMED_DUPLICATE_SECTION,
        args=(b"dispatch", b"run"),
        expected_status="malformed",
        expected_data=INI_MALFORMED_DUPLICATE_SECTION,
    ),
    Case(
        name="ini_malformed_duplicate_key",
        kind="malformed",
        input=INI_MALFORMED_DUPLICATE_KEY,
        args=(b"dispatch", b"run"),
        expected_status="malformed",
        expected_data=INI_MALFORMED_DUPLICATE_KEY,
    ),
)

JSON_POSITIVE = (
    b"{\n"
    b"  \"schema_version\": 1,\n"
    b"  \"adapter\": {\n"
    b"    \"name\": \"transport-a\",\n"
    b"    \"mode\": \"local\"\n"
    b"  },\n"
    b"  \"keys\": [\n"
    b"    {\n"
    b"      \"key_id\": \"k-old-1\",\n"
    b"      \"purpose\": \"sign\",\n"
    b"      \"material\": \"m-111\"\n"
    b"    }\n"
    b"  ],\n"
    b"  \"note\": \"keep\"\n"
    b"}\n"
)
JSON_POSITIVE_EXPECTED = (
    b"{\n"
    b"  \"schema_version\": 2,\n"
    b"  \"adapter\": {\n"
    b"    \"name\": \"transport-a\",\n"
    b"    \"mode\": \"local\"\n"
    b"  },\n"
    b"  \"keys\": [\n"
    b"    {\n"
    b"      \"id\": \"k-old-1\",\n"
    b"      \"purpose\": \"sign\",\n"
    b"      \"material\": \"m-111\",\n"
    b"      \"origin\": \"legacy\"\n"
    b"    }\n"
    b"  ],\n"
    b"  \"note\": \"keep\"\n"
    b"}\n"
)

JSON_NEW_POSITIVE = (
    b"{\n"
    b"  \"schema_version\": 1,\n"
    b"  \"adapter\": {\n"
    b"    \"name\": \"adapter-zeta-991\",\n"
    b"    \"transport\": \"pipe\"\n"
    b"  },\n"
    b"  \"keys\": [\n"
    b"    {\n"
    b"      \"key_id\": \"fresh-key-4b71\",\n"
    b"      \"purpose\": \"verify\",\n"
    b"      \"material\": \"m-9001\",\n"
    b"      \"expires\": \"2031-02-03\"\n"
    b"    }\n"
    b"  ],\n"
    b"  \"region\": \"north-2\"\n"
    b"}\n"
)
JSON_NEW_EXPECTED = (
    b"{\n"
    b"  \"schema_version\": 2,\n"
    b"  \"adapter\": {\n"
    b"    \"name\": \"adapter-zeta-991\",\n"
    b"    \"transport\": \"pipe\"\n"
    b"  },\n"
    b"  \"keys\": [\n"
    b"    {\n"
    b"      \"id\": \"fresh-key-4b71\",\n"
    b"      \"purpose\": \"verify\",\n"
    b"      \"material\": \"m-9001\",\n"
    b"      \"expires\": \"2031-02-03\",\n"
    b"      \"origin\": \"legacy\"\n"
    b"    }\n"
    b"  ],\n"
    b"  \"region\": \"north-2\"\n"
    b"}\n"
)

JSON_NOOP = (
    b"{\n"
    b"  \"schema_version\": 2,\n"
    b"  \"adapter\": {\n"
    b"    \"name\": \"transport-a\",\n"
    b"    \"mode\": \"local\"\n"
    b"  },\n"
    b"  \"keys\": [\n"
    b"    {\n"
    b"      \"id\": \"k-2\",\n"
    b"      \"purpose\": \"sign\",\n"
    b"      \"material\": \"m-222\",\n"
    b"      \"origin\": \"native\"\n"
    b"    }\n"
    b"  ]\n"
    b"}\n"
)

JSON_CONFLICT_BOTH = (
    b"{\"schema_version\":1,\"adapter\":{},\"keys\":["
    b"{\"key_id\":\"k1\",\"id\":\"k2\",\"purpose\":\"sign\"}]}\n"
)
JSON_CONFLICT_DUPLICATE_ID = (
    b"{\"schema_version\":1,\"adapter\":{},\"keys\":["
    b"{\"key_id\":\"dup\",\"purpose\":\"a\"},"
    b"{\"key_id\":\"dup\",\"purpose\":\"b\"}]}\n"
)
JSON_MALFORMED_DUPLICATE_KEY = (
    b"{\"schema_version\":1,\"schema_version\":1,\"adapter\":{},\"keys\":[]}\n"
)
JSON_MALFORMED_INVALID = b"{\"schema_version\": 1, \"adapter\": "
JSON_MALFORMED_MISSING_KEY_ID = (
    b"{\"schema_version\":1,\"adapter\":{},\"keys\":["
    b"{\"id\":\"x\",\"purpose\":\"a\"}]}\n"
)

PROJECT2_CASES = (
    Case(
        name="json_positive_migrate",
        kind="positive",
        input=JSON_POSITIVE,
        args=(),
        expected_status="ok",
        expected_data=JSON_POSITIVE_EXPECTED,
    ),
    Case(
        name="json_positive_new_value",
        kind="positive",
        input=JSON_NEW_POSITIVE,
        args=(),
        expected_status="ok",
        expected_data=JSON_NEW_EXPECTED,
    ),
    Case(
        name="json_noop_schema_two",
        kind="noop",
        input=JSON_NOOP,
        args=(),
        expected_status="noop",
        expected_data=JSON_NOOP,
    ),
    Case(
        name="json_conflict_both_key_fields",
        kind="conflict",
        input=JSON_CONFLICT_BOTH,
        args=(),
        expected_status="conflict",
        expected_data=JSON_CONFLICT_BOTH,
    ),
    Case(
        name="json_conflict_duplicate_key_ids",
        kind="conflict",
        input=JSON_CONFLICT_DUPLICATE_ID,
        args=(),
        expected_status="conflict",
        expected_data=JSON_CONFLICT_DUPLICATE_ID,
    ),
    Case(
        name="json_malformed_duplicate_json_key",
        kind="malformed",
        input=JSON_MALFORMED_DUPLICATE_KEY,
        args=(),
        expected_status="malformed",
        expected_data=JSON_MALFORMED_DUPLICATE_KEY,
    ),
    Case(
        name="json_malformed_invalid_json",
        kind="malformed",
        input=JSON_MALFORMED_INVALID,
        args=(),
        expected_status="malformed",
        expected_data=JSON_MALFORMED_INVALID,
    ),
    Case(
        name="json_malformed_missing_key_id",
        kind="malformed",
        input=JSON_MALFORMED_MISSING_KEY_ID,
        args=(),
        expected_status="malformed",
        expected_data=JSON_MALFORMED_MISSING_KEY_ID,
    ),
)

PROJECT1 = Project(
    name="ini_command_registry",
    manual=manual_ini_add,
    generator=generator_ini_add,
    cases=PROJECT1_CASES,
    generate=generate_ini_cases,
)

PROJECT2 = Project(
    name="json_adapter_manifest_migration",
    manual=manual_json_migrate,
    generator=generator_json_migrate,
    cases=PROJECT2_CASES,
    generate=generate_json_cases,
)

PROJECTS = (PROJECT1, PROJECT2)


def paired_measure(project: Project, cases: Optional[Tuple[Case, ...]] = None) -> Measurement:
    selected = project.cases if cases is None else cases
    equal = 0
    mismatches = []
    manual_status: Dict[str, int] = {}
    generator_status: Dict[str, int] = {}

    for case in selected:
        manual_result = project.manual(case.input, *case.args)
        generator_result = project.generator(case.input, *case.args)

        manual_status[manual_result.status] = manual_status.get(manual_result.status, 0) + 1
        generator_status[generator_result.status] = generator_status.get(generator_result.status, 0) + 1

        same = (
            manual_result.status == generator_result.status
            and manual_result.data == generator_result.data
        )
        if same:
            equal += 1
        else:
            mismatches.append((case.name, manual_result.status, generator_result.status))

    return Measurement(
        project=project.name,
        total=len(selected),
        equal=equal,
        mismatches=tuple(mismatches),
        manual_status=manual_status,
        generator_status=generator_status,
    )
