#!/usr/bin/env python3
import argparse
import json
import os
import re
import subprocess
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

import cohort

LEDGER_SCHEMA = "alpha-lockstep-ledger/1"
MAX_READ_BYTES = 4 * 1024 * 1024
GIT_ENV = cohort.make_env()

DEP_TABLES = ("dependencies", "dev-dependencies", "build-dependencies")
SEMVER_EXACT = re.compile(
    r"^[0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?$"
)


def canonical_json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def git_run(repo, args):
    cmd = [
        "git",
        "--no-replace-objects",
        "--no-pager",
        "-c",
        "core.quotepath=false",
        "--git-dir=" + str(repo),
    ] + list(args)
    try:
        proc = subprocess.run(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env=GIT_ENV,
            shell=False,
            timeout=120,
        )
    except (OSError, subprocess.SubprocessError):
        return False, b""
    if proc.returncode != 0:
        return False, b""
    return True, proc.stdout


def get_file(repo, rev, path, cache):
    ok, out = git_run(repo, ["rev-parse", "--verify", "--quiet", rev + ":" + path])
    if not ok:
        return {"status": "missing", "oid": None, "data": None}
    oid = out.decode("utf-8", "replace").strip()
    if oid in cache:
        return cache[oid]

    ok, out = git_run(repo, ["cat-file", "-s", oid])
    if not ok:
        result = {"status": "read_failed", "oid": oid, "data": None}
        cache[oid] = result
        return result

    try:
        size = int(out.decode("utf-8", "replace").strip())
    except ValueError:
        result = {"status": "read_failed", "oid": oid, "data": None}
        cache[oid] = result
        return result

    if size > MAX_READ_BYTES:
        result = {"status": "too_large", "oid": oid, "data": None}
        cache[oid] = result
        return result

    ok, data = git_run(repo, ["cat-file", "blob", oid])
    if not ok:
        result = {"status": "read_failed", "oid": oid, "data": None}
    else:
        result = {"status": "ok", "oid": oid, "data": data}
    cache[oid] = result
    return result


def parse_string_literal(value):
    value = value.strip()
    if len(value) >= 2 and value[0] in ('"', "'") and value[-1] == value[0]:
        return value[1:-1]
    return None


def strip_toml_comment(line):
    out = []
    quote = None
    escaped = False
    for ch in line:
        if quote is not None:
            out.append(ch)
            if quote == '"' and ch == "\\" and not escaped:
                escaped = True
            elif ch == quote and not escaped:
                quote = None
            else:
                escaped = False
        else:
            if ch in ('"', "'"):
                quote = ch
                out.append(ch)
            elif ch == "#":
                break
            else:
                out.append(ch)
    return "".join(out)


def unquote_key(key):
    key = key.strip()
    literal = parse_string_literal(key)
    if literal is not None:
        return literal
    if re.match(r"^[A-Za-z0-9_-]+$", key):
        return key
    return None


def classify_cargo_section(section):
    if section in DEP_TABLES:
        return "deps", None
    match = re.match(
        r"^(dependencies|dev-dependencies|build-dependencies)\.([A-Za-z0-9_-]+)$",
        section,
    )
    if match:
        return "sub", match.group(2)
    for table in DEP_TABLES:
        if section.startswith("target.") and section.endswith("." + table):
            return "deps", None
    if "dependencies" in section or section.startswith("workspace."):
        return "unsupported_dep_section", None
    return "other", None


def extract_inline_field(value, field):
    text = value.strip()
    if not (text.startswith("{") and text.endswith("}")):
        return None
    inner = text[1:-1]
    index = 0
    length = len(inner)
    while index < length:
        while index < length and inner[index] in " \t\r\n,":
            index += 1
        if index >= length:
            break
        if inner[index] in ('"', "'"):
            parsed = toml_string_at(inner, index)
            if parsed is None:
                return None
            key = parsed[0]
            index = parsed[1]
        else:
            start = index
            while index < length and inner[index] not in "= \t\r\n,":
                index += 1
            key = inner[start:index]
        while index < length and inner[index] in " \t\r\n":
            index += 1
        if index >= length or inner[index] != "=":
            while index < length and inner[index] != ",":
                if inner[index] in ('"', "'"):
                    parsed = toml_string_at(inner, index)
                    if parsed is None:
                        return None
                    index = parsed[1]
                else:
                    index += 1
            continue
        index += 1
        while index < length and inner[index] in " \t\r\n":
            index += 1
        if key == field:
            parsed = toml_string_at(inner, index)
            if parsed is None:
                return None
            return parsed[0]
        if index < length and inner[index] in ('"', "'"):
            parsed = toml_string_at(inner, index)
            if parsed is None:
                return None
            index = parsed[1]
        else:
            while index < length and inner[index] != ",":
                index += 1
    return None


def parse_cargo_manifest(data):
    text = data.decode("utf-8", "replace")
    deps = {}
    unsupported = 0
    section = "other"
    sub_key = None
    sub_ver = None
    sub_pkg = None

    def finalize_sub():
        nonlocal sub_key, sub_ver, sub_pkg
        if sub_key is not None and sub_ver:
            deps[sub_key] = {"package": sub_pkg or sub_key, "version": sub_ver}
        sub_key = None
        sub_ver = None
        sub_pkg = None

    def handle_root(line):
        nonlocal unsupported
        if "=" not in line:
            unsupported += 1
            return
        key_raw, val = line.split("=", 1)
        parts = key_raw.strip().split(".")
        key = unquote_key(parts[0])
        if key is None:
            unsupported += 1
            return
        val = val.strip()
        if len(parts) > 1:
            if len(parts) == 2 and parts[1].strip() in ("version", "package"):
                literal = parse_string_literal(val)
                if literal is None:
                    unsupported += 1
                    return
                item = deps.setdefault(
                    key, {"package": key, "version": None}
                )
                if parts[1].strip() == "version":
                    item["version"] = literal
                else:
                    item["package"] = literal
            else:
                unsupported += 1
            return

        literal = parse_string_literal(val)
        if literal is not None:
            deps[key] = {"package": key, "version": literal}
            return

        if val.startswith("{") and val.endswith("}"):
            ver = extract_inline_field(val, "version")
            pkg = extract_inline_field(val, "package")
            if ver:
                deps[key] = {"package": pkg or key, "version": ver}
            elif "version" in val and "version.workspace" not in val:
                unsupported += 1
            return

        if val.startswith("{"):
            unsupported += 1

    def handle_sub(line):
        nonlocal unsupported, sub_ver, sub_pkg
        if "=" not in line:
            unsupported += 1
            return
        key_raw, val = line.split("=", 1)
        key = unquote_key(key_raw)
        if key is None:
            unsupported += 1
            return
        if key == "version":
            literal = parse_string_literal(val)
            if literal is None:
                unsupported += 1
            else:
                sub_ver = literal
        elif key == "package":
            literal = parse_string_literal(val)
            if literal is None:
                unsupported += 1
            else:
                sub_pkg = literal

    for raw in text.splitlines():
        line = strip_toml_comment(raw).strip()
        if not line:
            continue
        if line.startswith("[["):
            finalize_sub()
            section = "other"
            continue
        if line.startswith("[") and line.endswith("]"):
            finalize_sub()
            sec = line[1:-1].strip()
            section, sub = classify_cargo_section(sec)
            if section == "sub":
                sub_key = sub
                sub_ver = None
                sub_pkg = None
            continue
        if section == "deps":
            handle_root(line)
        elif section == "sub":
            handle_sub(line)
        elif section == "unsupported_dep_section":
            unsupported += 1

    finalize_sub()
    clean = {}
    for key, value in deps.items():
        if value.get("version"):
            clean[key] = value
    return {
        "status": "ok",
        "deps": clean,
        "unsupported": unsupported,
        "schema": "cargo-manifest",
    }


def toml_string_at(text, index):
    if index >= len(text) or text[index] not in ('"', "'"):
        return None
    quote = text[index]
    index += 1
    out = []
    while index < len(text):
        ch = text[index]
        if ch == quote:
            return "".join(out), index + 1
        if ch in ("\n", "\r"):
            return None
        if quote == '"' and ch == "\\":
            index += 1
            if index >= len(text):
                return None
            esc = text[index]
            simple = {
                "b": "\b",
                "t": "\t",
                "n": "\n",
                "f": "\f",
                "r": "\r",
                '"': '"',
                "\\": "\\",
            }
            if esc in simple:
                out.append(simple[esc])
                index += 1
                continue
            if esc in ("u", "U"):
                width = 4 if esc == "u" else 8
                digits = text[index + 1 : index + 1 + width]
                if (
                    len(digits) != width
                    or re.match(r"^[0-9A-Fa-f]+$", digits) is None
                ):
                    return None
                try:
                    out.append(chr(int(digits, 16)))
                except ValueError:
                    return None
                index += 1 + width
                continue
            return None
        out.append(ch)
        index += 1
    return None


def parse_toml_string_array(value):
    text = value.strip()
    if len(text) < 2 or text[0] != "[" or text[-1] != "]":
        return None
    inner = text[1:-1]
    items = []
    index = 0
    length = len(inner)
    while True:
        while index < length and inner[index] in (" ", "\t", "\r", "\n"):
            index += 1
        if index >= length:
            break
        parsed = toml_string_at(inner, index)
        if parsed is None:
            return None
        items.append(parsed[0])
        index = parsed[1]
        while index < length and inner[index] in (" ", "\t", "\r", "\n"):
            index += 1
        if index >= length:
            break
        if inner[index] != ",":
            return None
        index += 1
        while index < length and inner[index] in (" ", "\t", "\r", "\n"):
            index += 1
        if index >= length:
            break
    return items


def toml_array_state(value):
    depth = 0
    index = 0
    started = False
    while index < len(value):
        ch = value[index]
        if ch in ('"', "'"):
            parsed = toml_string_at(value, index)
            if parsed is None:
                return "malformed"
            index = parsed[1]
            continue
        if ch == "[":
            depth += 1
            started = True
        elif ch == "]":
            if not started or depth <= 0:
                return "malformed"
            depth -= 1
            if depth == 0:
                return "complete"
        index += 1
    if not started:
        return "malformed"
    return "incomplete"


def parse_cargo_lock(data):
    text = data.decode("utf-8", "replace")
    packages = set()
    top_version = None
    unsupported = 0
    current = None
    in_package = False
    pending_array = None

    def finish_package():
        nonlocal current, unsupported
        if current is not None:
            if current.get("name") and current.get("version"):
                packages.add((current["name"], current["version"]))
            else:
                unsupported += 1
        current = None

    for raw in text.splitlines():
        line = strip_toml_comment(raw).strip()
        if not line:
            continue
        if pending_array is not None:
            if line.startswith("["):
                unsupported += 1
                pending_array = None
            else:
                pending_array += "\n" + line
                state = toml_array_state(pending_array)
                if state == "incomplete":
                    continue
                if state != "complete":
                    unsupported += 1
                elif parse_toml_string_array(pending_array) is None:
                    unsupported += 1
                pending_array = None
                continue
        if line.startswith("[["):
            finish_package()
            if line == "[[package]]":
                current = {}
                in_package = True
            else:
                in_package = False
            continue
        if line.startswith("[") and line.endswith("]"):
            finish_package()
            in_package = False
            continue
        if "=" not in line:
            unsupported += 1
            continue
        key_raw, val = line.split("=", 1)
        key = key_raw.strip()
        val = val.strip()
        if val.startswith("["):
            if in_package and current is not None and key in ("name", "version"):
                current[key] = None
            if not in_package and key == "version":
                unsupported += 1
            state = toml_array_state(val)
            if state == "complete":
                if parse_toml_string_array(val) is None:
                    unsupported += 1
            elif state == "incomplete":
                pending_array = val
            else:
                unsupported += 1
            continue
        literal = parse_string_literal(val)
        scalar = literal if literal is not None else val
        if in_package and current is not None:
            if key == "name":
                current["name"] = literal
            elif key == "version":
                current["version"] = literal
            elif key == "dependencies":
                unsupported += 1
        elif key == "version":
            top_version = scalar

    if pending_array is not None:
        unsupported += 1
    finish_package()

    if top_version is None:
        schema = "cargo-lock-v0"
    elif re.match(r"^[0-9]+$", str(top_version)):
        schema = "cargo-lock-v" + str(top_version)
    else:
        schema = "cargo-lock-unsupported"
        unsupported += 1

    status = "ok" if unsupported == 0 else "unsupported"
    return {
        "status": status,
        "packages": packages,
        "unsupported": unsupported,
        "schema": schema,
    }


def parse_go_mod(data):
    text = data.decode("utf-8", "replace")
    deps = {}
    unsupported = 0
    schema = "go-mod-go-unknown"
    in_require = False

    for raw in text.splitlines():
        stripped = raw.strip()
        if not stripped:
            continue
        code = stripped.split("//", 1)[0].strip()
        if not code:
            continue
        indirect = "// indirect" in stripped

        if in_require:
            if code == ")":
                in_require = False
                continue
            parts = code.split()
            if len(parts) != 2:
                unsupported += 1
                continue
            module, version = parts
            if not version.startswith("v"):
                unsupported += 1
                continue
            if not indirect:
                deps[module] = version
            continue

        if code.startswith("go "):
            parts = code.split()
            if len(parts) == 2:
                schema = "go-mod-go" + parts[1]
            else:
                unsupported += 1
            continue
        if code.startswith("module "):
            continue
        if code.startswith("require"):
            rest = code[len("require") :].strip()
            if rest.startswith("("):
                if rest == "(":
                    in_require = True
                else:
                    unsupported += 1
            else:
                parts = rest.split()
                if len(parts) != 2:
                    unsupported += 1
                    continue
                module, version = parts
                if not version.startswith("v"):
                    unsupported += 1
                elif not indirect:
                    deps[module] = version
            continue
        if (
            code.startswith("replace")
            or code.startswith("exclude")
            or code.startswith("retract")
            or code.startswith("tool")
            or code.startswith("godebug")
        ):
            continue

    if in_require:
        unsupported += 1
    return {
        "status": "ok",
        "deps": deps,
        "unsupported": unsupported,
        "schema": schema,
    }


def parse_go_sum(data):
    text = data.decode("utf-8", "replace")
    packages = set()
    unsupported = 0
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        parts = line.split()
        if len(parts) != 3:
            unsupported += 1
            continue
        module, version, _hash = parts
        if version.endswith("/go.mod"):
            version = version[: -len("/go.mod")]
        packages.add((module, version))
    return {
        "status": "ok" if unsupported == 0 else "unsupported",
        "packages": packages,
        "unsupported": unsupported,
        "schema": "go-sum",
    }


def parse_file(kind, file_res, cache):
    if file_res["status"] != "ok":
        return {
            "status": file_res["status"],
            "deps": {},
            "packages": set(),
            "unsupported": 0,
            "schema": kind + "-missing",
        }
    key = (kind, file_res["oid"])
    if key in cache:
        return cache[key]
    if kind == "cargo_manifest":
        result = parse_cargo_manifest(file_res["data"])
    elif kind == "cargo_lock":
        result = parse_cargo_lock(file_res["data"])
    elif kind == "go_mod":
        result = parse_go_mod(file_res["data"])
    elif kind == "go_sum":
        result = parse_go_sum(file_res["data"])
    else:
        result = {
            "status": "unsupported",
            "deps": {},
            "packages": set(),
            "unsupported": 1,
            "schema": kind + "-unsupported",
        }
    cache[key] = result
    return result


def cargo_literal_version(req):
    if req is None:
        return None
    value = req.strip()
    if value.startswith("="):
        value = value[1:].strip()
    elif any(token in value for token in ("^", "~", "<", ">", "*", ",", " ")):
        return None
    if SEMVER_EXACT.match(value):
        return value
    return None


def project_kind(project):
    exts = cohort.PROJECT_EXTS.get(project, ())
    if ".rs" in exts:
        return "cargo"
    if ".go" in exts:
        return "go"
    return None


def manifest_and_lock_paths(kind):
    if kind == "cargo":
        return "Cargo.toml", "Cargo.lock"
    return "go.mod", "go.sum"


def manifest_parse_kind(kind):
    return "cargo_manifest" if kind == "cargo" else "go_mod"


def lock_parse_kind(kind):
    return "cargo_lock" if kind == "cargo" else "go_sum"


def schema_signature(kind, repo, rev, manifest_res, bytes_cache, parse_cache):
    if kind == "cargo":
        lock_f = get_file(repo, rev, "Cargo.lock", bytes_cache)
        lock_res = parse_file("cargo_lock", lock_f, parse_cache)
        if lock_res["status"] == "ok":
            return lock_res["schema"]
        return "unknown"
    if manifest_res["status"] == "ok":
        return manifest_res["schema"]
    return "unknown"


def missing_row(project, index, reason):
    return {
        "ledger_schema": LEDGER_SCHEMA,
        "project": project,
        "index": index,
        "status": "missing",
        "reason": reason,
        "parent": None,
        "revision": None,
        "schema_signature": "unknown",
        "changed": 0,
        "obligations": 0,
        "positive_revisions": 0,
        "positive_count": 0,
        "distinct_positive_targets": 0,
        "missing": 0,
        "unsupported": 0,
        "unpaired": 0,
        "old_present": 0,
        "_targets": set(),
    }


def process_project(root, project, pin):
    kind = project_kind(project)
    repo = root / (project + ".git")
    rows = []
    commits = []
    history_reason = None

    if kind is None:
        return [missing_row(project, i, "unsupported_project") for i in range(cohort.REQUIRED_CHANGES)]

    if not repo.is_dir():
        history_reason = "repo_missing"
    else:
        ok, output = git_run(
            repo,
            [
                "rev-list",
                "--first-parent",
                "--max-count=" + str(cohort.REQUIRED_REVISIONS),
                pin,
            ],
        )
        if not ok:
            history_reason = "pin_or_repo_unreadable"
        else:
            commits = [
                token
                for token in output.decode("utf-8", "replace").split()
                if token
            ][: cohort.REQUIRED_REVISIONS]
            commits.reverse()
            if len(commits) < cohort.REQUIRED_REVISIONS:
                history_reason = "shallow_history"

    available = min(cohort.REQUIRED_CHANGES, max(0, len(commits) - 1))
    start_index = cohort.REQUIRED_CHANGES - available
    for index in range(start_index):
        rows.append(missing_row(project, index, history_reason or "shallow_history"))

    manifest_path, lock_path = manifest_and_lock_paths(kind)
    man_kind = manifest_parse_kind(kind)
    lock_kind = lock_parse_kind(kind)
    bytes_cache = {}
    parse_cache = {}

    for offset in range(available):
        index = start_index + offset
        parent = commits[offset]
        child = commits[offset + 1]

        old_man_f = get_file(repo, parent, manifest_path, bytes_cache)
        new_man_f = get_file(repo, child, manifest_path, bytes_cache)
        old_man = parse_file(man_kind, old_man_f, parse_cache)
        new_man = parse_file(man_kind, new_man_f, parse_cache)
        sig = schema_signature(kind, repo, child, new_man, bytes_cache, parse_cache)

        changed = 0
        obligations = 0
        positive = 0
        missing = 0
        unpaired = 0
        old_present = 0
        unsupported = int(new_man.get("unsupported", 0))
        manifest_status = "ok"
        for man in (old_man, new_man):
            if man["status"] == "missing":
                missing += 1
                manifest_status = "missing"
            elif man["status"] != "ok":
                unsupported += 1
                if manifest_status == "ok":
                    manifest_status = "unsupported"
        targets = []
        pos_targets = set()

        if old_man["status"] == "ok" and new_man["status"] == "ok":
            old_deps = old_man.get("deps", {})
            new_deps = new_man.get("deps", {})
            common = sorted(set(old_deps) & set(new_deps))

            if kind == "go":
                for module in common:
                    old_ver = old_deps[module]
                    new_ver = new_deps[module]
                    if old_ver != new_ver:
                        changed += 1
                        targets.append((module, new_ver))
            else:
                for key in common:
                    old_dep = old_deps[key]
                    new_dep = new_deps[key]
                    if old_dep.get("version") != new_dep.get("version"):
                        changed += 1
                        if old_dep.get("package") != new_dep.get("package"):
                            unsupported += 1
                            continue
                        literal = cargo_literal_version(new_dep.get("version"))
                        if literal is None:
                            unsupported += 1
                            continue
                        targets.append((new_dep["package"], literal))

            if targets:
                old_lock_f = get_file(repo, parent, lock_path, bytes_cache)
                new_lock_f = get_file(repo, child, lock_path, bytes_cache)
                old_lock = parse_file(lock_kind, old_lock_f, parse_cache)
                new_lock = parse_file(lock_kind, new_lock_f, parse_cache)
                current_ok = new_lock["status"] == "ok"
                old_ok = old_lock["status"] == "ok"
                current_packages = new_lock.get("packages", set())
                old_packages = old_lock.get("packages", set())

                for target in targets:
                    obligations += 1
                    if not current_ok:
                        missing += 1
                        continue
                    if target not in current_packages:
                        missing += 1
                        continue
                    if old_ok and target not in old_packages:
                        positive += 1
                        pos_targets.add(target)
                    elif old_ok:
                        old_present += 1
                    else:
                        unpaired += 1

        rows.append(
            {
                "ledger_schema": LEDGER_SCHEMA,
                "project": project,
                "index": index,
                "status": manifest_status,
                "reason": None,
                "parent": parent,
                "revision": child,
                "schema_signature": sig,
                "changed": changed,
                "obligations": obligations,
                "positive_revisions": 1 if positive > 0 else 0,
                "positive_count": positive,
                "distinct_positive_targets": len(pos_targets),
                "missing": missing,
                "unsupported": unsupported,
                "unpaired": unpaired,
                "old_present": old_present,
                "_targets": pos_targets,
            }
        )

    while len(rows) < cohort.REQUIRED_CHANGES:
        rows.append(
            missing_row(
                project,
                len(rows),
                history_reason or "missing_history",
            )
        )
    return rows[: cohort.REQUIRED_CHANGES]


def summarize_windows(project, rows):
    windows = []
    current = None
    for row in rows:
        sig = row["schema_signature"]
        if sig == "unknown":
            continue
        if current is None or current["sig"] != sig:
            if current is not None:
                windows.append(current)
            current = {
                "project": project,
                "sig": sig,
                "first": row["index"],
                "last": row["index"],
                "rows": [],
            }
        current["last"] = row["index"]
        current["rows"].append(row)
    if current is not None:
        windows.append(current)

    out = []
    for item in windows:
        wrows = item["rows"]
        pos_rows = [r for r in wrows if r["positive_revisions"] > 0]
        all_targets = set()
        for row in wrows:
            all_targets.update(row.get("_targets", set()))

        start = None
        w3_distinct = 0
        for i in range(max(0, len(pos_rows) - 2)):
            block_targets = set()
            for row in pos_rows[i : i + 3]:
                block_targets.update(row.get("_targets", set()))
            if len(block_targets) >= 2:
                start = i
                w3_distinct = len(block_targets)
                break

        w8_revs = 0
        w8_distinct = 0
        residual = 0
        if start is not None:
            window8 = pos_rows[start : start + 8]
            w8_revs = len(window8)
            w8_targets = set()
            for row in window8:
                w8_targets.update(row.get("_targets", set()))
            w8_distinct = len(w8_targets)
            consumed = min(len(pos_rows), start + 8)
            residual = len(pos_rows) - consumed

        out.append(
            {
                "project": item["project"],
                "schema": item["sig"],
                "first": item["first"],
                "last": item["last"],
                "changes": len(wrows),
                "positive_revisions": len(pos_rows),
                "positive_obligations": sum(r["positive_count"] for r in wrows),
                "distinct_targets": len(all_targets),
                "missing": sum(r["missing"] for r in wrows),
                "unsupported": sum(r["unsupported"] for r in wrows),
                "w3": (3 if start is not None else 0, w3_distinct),
                "w8": (w8_revs, w8_distinct),
                "residual": residual,
            }
        )
    return out


def public_row(row):
    return {key: value for key, value in row.items() if not key.startswith("_")}


def render_markdown(project_summaries):
    out = []
    out.append("# Lockstep recurrence summary")
    out.append("")
    out.append(
        "Ledger schema: `{}`. Read-only scan of {} revisions per relevant project. No files written."
        .format(LEDGER_SCHEMA, cohort.REQUIRED_REVISIONS)
    )
    out.append("")
    out.append(
        "Generators cargo and go are expected for Rust and Go projects but are not proven installed; static repository files only."
    )
    out.append("")
    out.append(
        "| Project | Schema signature | Range | Chg | PosRev | PosObl | Distinct | Missing | Unsup | W3 d/r | W8 r/d | Resid |"
    )
    out.append(
        "| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"
    )
    for item in project_summaries:
        out.append(
            "| {} | {} | {}-{} | {} | {} | {} | {} | {} | {} | {}/{} | {}/{} | {} |".format(
                item["project"],
                item["schema"],
                item["first"],
                item["last"],
                item["changes"],
                item["positive_revisions"],
                item["positive_obligations"],
                item["distinct_targets"],
                item["missing"],
                item["unsupported"],
                item["w3"][0],
                item["w3"][1],
                item["w8"][0],
                item["w8"][1],
                item["residual"],
            )
        )
    out.append("")
    out.append(
        "W3 d/r is distinct positive targets over the first qualifying 3 positive revisions with at least 2 target values. W8 r/d starts there and includes up to 5 later positive revisions. Resid counts later positive revisions. Multiple required targets can share one revision."
    )
    out.append("")
    out.append(
        "Cargo targets use literal version text. A bare semver is a textual lower-bound coincidence, not exact; only a leading '=' is exact. Only changes to existing dependencies are counted; added or removed dependencies are outside this estimand."
    )
    out.append("")
    out.append(
        "Rows with unknown schema signature (missing or unreadable manifest or lock) are excluded from schema windows and remain in the ledger with missing and unsupported counts."
    )
    out.append("")
    out.append(
        "Counts are descriptive only. They do not establish licensing, eligibility, intent, independence, or installed tool availability. Schema windows use observed schema signatures only and exclude unknown signatures."
    )
    return "\n".join(out) + "\n"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("root")
    parser.add_argument("--ledger", action="store_true")
    args = parser.parse_args()

    root = os.path.abspath(args.root)
    if not os.path.isdir(root):
        sys.stderr.write("root directory not found\n")
        return 2

    root_path = os.path.join(root, "")
    root_obj = __import__("pathlib").Path(root_path)

    all_rows = []
    window_summaries = []
    for project, _repository, pin in cohort.PROJECTS:
        if project_kind(project) is None:
            continue
        rows = process_project(root_obj, project, pin)
        all_rows.extend(rows)
        window_summaries.extend(summarize_windows(project, rows))

    if args.ledger:
        lines = [canonical_json(public_row(row)) for row in all_rows]
        sys.stdout.write("\n".join(lines) + ("\n" if lines else ""))
        return 0

    sys.stdout.write(render_markdown(window_summaries))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
