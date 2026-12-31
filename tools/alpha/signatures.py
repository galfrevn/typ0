import csv
import json
import re
import subprocess
import sys
from collections import Counter

INPUT_PATH = "plans/alpha/investigacion/muestra.csv"
SYS_HEADER_PATH = "csrc/sys.h"
SYS_BLOOD_PATH = "src/sys.blood"
BLOOD_GLOB = "src/*.blood"

REV_RE = re.compile(r"^[0-9a-f]+$")
SYMBOL_RE = re.compile(r"^sys_[A-Za-z_][A-Za-z0-9_]*$")
CONSUMER_RE = re.compile(r"C[.]([a-zA-Z_0-9]+)[(]")

RETURN_TYPE_MAP = {
    "int32_t": "i32",
    "uint32_t": "u32",
    "int64_t": "i64",
    "uint64_t": "u64",
    "void": "none",
}

SCALAR_MAP = {
    "int32_t": "i32",
    "uint32_t": "u32",
    "int64_t": "i64",
    "uint64_t": "u64",
}

OUTCOME_KEYS = ("tp", "tn", "fp", "miss", "wrong_signature", "unknown")

show_cache = {}
consumer_cache = {}


def run_git(args):
    try:
        proc = subprocess.run(
            args,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except OSError as exc:
        return None, str(exc)
    return proc, None


def git_show(rev, path):
    key = (rev, path)
    if key in show_cache:
        return show_cache[key]
    proc, exc = run_git([
        "git", "--no-replace-objects", "show", f"{rev}:{path}",
    ])
    show_cache[key] = None if (exc is not None or proc.returncode != 0) else proc.stdout
    return show_cache[key]


def git_consumers(rev):
    if rev in consumer_cache:
        return consumer_cache[rev]
    proc, exc = run_git([
        "git", "--no-replace-objects", "grep", "-n", "-E",
        r"C[.][a-zA-Z_0-9]+[(]",
        rev, "--", BLOOD_GLOB, ":(exclude)src/sys.blood",
    ])
    if exc is not None or proc.returncode not in (0, 1):
        result = None
    elif proc.returncode == 1:
        result = set()
    else:
        result = {m.group(1) for m in CONSUMER_RE.finditer(proc.stdout)}
    consumer_cache[rev] = result
    return result


def strip_c_comments(text):
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    text = re.sub(r"//[^\n]*", "", text)
    return text


def find_c_prototype(header, symbol):
    pattern = re.compile(
        r"(?m)^[ \t]*([A-Za-z_][A-Za-z0-9_]*)[ \t]+"
        + re.escape(symbol)
        + r"\s*\((.*?)\)\s*;",
        re.S,
    )
    match = pattern.search(strip_c_comments(header))
    if not match:
        return None
    return match.group(1).strip(), match.group(2).strip()


def split_c_params(text):
    text = text.strip()
    if not text or text == "void":
        return []
    return [part.strip() for part in text.split(",") if part.strip()]


def parse_c_param(param):
    text = re.sub(r"\s+", " ", param.strip())
    if re.fullmatch(r"const\s+uint8_t\s*\*\s*(?:[A-Za-z_][A-Za-z0-9_]*)?", text):
        return ("const_u8_ptr", None)
    if re.fullmatch(r"uint8_t\s*\*\s*(?:[A-Za-z_][A-Za-z0-9_]*)?", text):
        return ("u8_ptr", None)
    if re.fullmatch(r"size_t(?:\s+[A-Za-z_][A-Za-z0-9_]*)?", text):
        return ("size_t", None)
    match = re.fullmatch(
        r"(int32_t|uint32_t|int64_t|uint64_t)(?:\s+[A-Za-z_][A-Za-z0-9_]*)?",
        text,
    )
    if match:
        return ("scalar", SCALAR_MAP[match.group(1)])
    return ("unknown", None)


def convert_prototype(proto, symbol):
    return_type, param_text = proto
    if return_type not in RETURN_TYPE_MAP:
        return None, "unsupported_return_type"
    result_type = RETURN_TYPE_MAP[return_type]
    kinds = [parse_c_param(part) for part in split_c_params(param_text)]
    params = []
    index = 0
    while index < len(kinds):
        kind, value = kinds[index]
        if kind == "unknown":
            return None, "unsupported_parameter"
        if kind in ("const_u8_ptr", "u8_ptr"):
            if index + 1 >= len(kinds) or kinds[index + 1][0] != "size_t":
                return None, "unsupported_parameter"
            params.append((kind == "u8_ptr", "[u8]"))
            index += 2
        elif kind == "scalar":
            params.append((False, value))
            index += 1
        else:
            return None, "unsupported_parameter"
    return (symbol[4:], tuple(params), result_type, symbol), None


def parse_blood_decls(text):
    pattern = re.compile(
        r"fn\s+([A-Za-z_][A-Za-z0-9_]*)\s*\((.*?)\)\s*"
        r"(?:->\s*([A-Za-z_][A-Za-z0-9_]*))?\s*"
        r"=\s*\"([^\"]+)\"\s*;",
        re.S,
    )
    decls = []
    for match in pattern.finditer(text):
        fn_name = match.group(1)
        param_text = match.group(2).strip()
        result_type = match.group(3) or "none"
        bind_symbol = match.group(4)
        params = []
        if param_text:
            ok = True
            for part in param_text.split(","):
                part = part.strip()
                if not part:
                    continue
                pm = re.fullmatch(
                    r"(mut\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*:\s*"
                    r"(\[[^\]]+\]|[A-Za-z_][A-Za-z0-9_]*)",
                    part,
                    re.S,
                )
                if not pm:
                    ok = False
                    break
                params.append((
                    pm.group(1) is not None,
                    re.sub(r"\s+", "", pm.group(3)),
                ))
            if not ok:
                continue
        decls.append((fn_name, tuple(params), result_type, bind_symbol))
    return decls


def make_counts():
    return {key: 0 for key in OUTCOME_KEYS}


def main():
    try:
        with open(INPUT_PATH, "r", encoding="utf-8", newline="") as handle:
            rows = list(csv.DictReader(handle))
    except OSError:
        print(json.dumps({"error": "input_unavailable"}, sort_keys=True))
        return 1

    # Phase 1: predictions. No target inspection.
    predictions = []
    for row_number, row in enumerate(rows, start=2):
        rev = (row.get("rev") or "").strip()
        symbol = (row.get("symbol") or "").strip()

        if not REV_RE.fullmatch(rev) or not SYMBOL_RE.fullmatch(symbol):
            predictions.append({
                "row": row,
                "row_number": row_number,
                "rev": rev,
                "symbol": symbol,
                "invalid": True,
                "conversion_unknown": True,
                "conversion_reason": "invalid_input",
                "has_consumer": False,
                "predicted_exposed": False,
                "expected": None,
            })
            continue

        header = git_show(rev, SYS_HEADER_PATH)
        if header is None:
            expected, conversion_reason = None, "header_unavailable"
        else:
            proto = find_c_prototype(header, symbol)
            if proto is None:
                expected, conversion_reason = None, "prototype_missing"
            else:
                expected, conversion_reason = convert_prototype(proto, symbol)
        conversion_unknown = expected is None

        used = git_consumers(rev)
        if used is None:
            print(json.dumps(
                {"error": "consumer_unavailable", "rev": rev}, sort_keys=True
            ))
            return 3

        has_consumer = symbol[4:] in used
        predicted_exposed = (not conversion_unknown) and has_consumer

        predictions.append({
            "row": row,
            "row_number": row_number,
            "rev": rev,
            "symbol": symbol,
            "invalid": False,
            "conversion_unknown": conversion_unknown,
            "conversion_reason": conversion_reason,
            "has_consumer": has_consumer,
            "predicted_exposed": predicted_exposed,
            "expected": expected,
        })

    # Phase 2: load targets for positive predictions. Fail if unavailable.
    target_decls = {}
    for pred in predictions:
        if not pred["predicted_exposed"]:
            continue
        rev = pred["rev"]
        if rev in target_decls:
            continue
        text = git_show(rev, SYS_BLOOD_PATH)
        if text is None:
            print(json.dumps(
                {"error": "actual_unavailable", "rev": rev}, sort_keys=True
            ))
            return 2
        target_decls[rev] = parse_blood_decls(text)

    # Phase 3: scoring and diagnostics.
    counts_by_rev = {}
    unknown_reasons = Counter()
    caller_mismatches = []
    manual_mismatches = []

    for pred in predictions:
        rev = pred["rev"]
        counts = counts_by_rev.setdefault(rev, make_counts())
        row = pred["row"]

        actual_value = (row.get("actual") or "").strip()
        if actual_value not in ("0", "1"):
            counts["unknown"] += 1
            unknown_reasons["actual_invalid"] += 1
            continue
        actual_exposed = actual_value == "1"

        if pred["conversion_unknown"]:
            outcome = "unknown"
            unknown_reasons[pred["conversion_reason"]] += 1
            our_correct = None
        elif pred["predicted_exposed"]:
            if not actual_exposed:
                outcome = "fp"
                our_correct = False
            else:
                decls = target_decls.get(rev)
                if decls is not None and pred["expected"] in decls:
                    outcome = "tp"
                    our_correct = True
                else:
                    outcome = "wrong_signature"
                    our_correct = False
        else:
            outcome = "miss" if actual_exposed else "tn"
            our_correct = not actual_exposed

        counts[outcome] += 1

        if pred["invalid"]:
            continue

        csv_caller = (row.get("caller") or "").strip()
        expected_caller = "1" if pred["has_consumer"] else "0"
        if csv_caller and csv_caller != expected_caller:
            caller_mismatches.append({
                "row": pred["row_number"],
                "rev": rev,
                "symbol": pred["symbol"],
                "csv": csv_caller,
                "computed": expected_caller,
            })

        manual = (row.get("manual_and_caller") or "").strip()
        if our_correct is not None and manual in ("match", "miss"):
            expected_manual = "match" if our_correct else "miss"
            if manual != expected_manual:
                manual_mismatches.append({
                    "row": pred["row_number"],
                    "rev": rev,
                    "symbol": pred["symbol"],
                    "csv": manual,
                    "computed": expected_manual,
                })

    totals = make_counts()
    for counts in counts_by_rev.values():
        for key in OUTCOME_KEYS:
            totals[key] += counts[key]

    report = {
        "per_revision": {rev: counts_by_rev[rev] for rev in sorted(counts_by_rev)},
        "totals": totals,
        "unknown_reasons": dict(sorted(unknown_reasons.items())),
        "caller_mismatches": caller_mismatches,
        "manual_and_caller_mismatches": manual_mismatches,
    }
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
