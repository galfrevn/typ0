import csv
import json
import re
import sys
import time

HEADER = [
    "id", "frente", "requiere", "responsable", "superficie", "entrega",
    "aceptacion", "estado", "clase", "ambito", "revisor"
]
PROFILES = ["PA0", "PA1", "PA2", "PF0", "PF1", "PS0", "PT0", "PW0"]
STATUS = {"pendiente", "en_curso", "en_revision", "aceptada", "bloqueada"}
IMPL = {
    "pendiente": "pending",
    "en_curso": "in_progress",
    "en_revision": "in_review",
    "aceptada": "accepted",
    "bloqueada": "blocked",
}
CONFORMANCE = {"pending", "simulated", "certified", "blocked", "revoked"}
NEGATIVE_RESULTS = {"adverse", "negative", "fail", "failed", "failure"}
RECORD_FIELDS = [
    "task", "component", "version", "core", "profile", "combination",
    "os", "arch", "policy", "permissions", "verifier", "evidence",
    "owner", "reviewer", "issued", "expires", "experiment_result",
    "exceptions", "technical_conformance"
]


def fail(msg):
    sys.stderr.write(msg + "\n")
    sys.exit(1)


def expected_ids():
    ids = []
    ranges = [
        ("C", 1, 9), ("F", 1, 15), ("V", 1, 5), ("L", 0, 14),
        ("S", 1, 3), ("U", 1, 7), ("I", 0, 14), ("R", 1, 10),
        ("E", 1, 3), ("G", 0, 11), ("P", 1, 4),
    ]
    for prefix, lo, hi in ranges:
        for n in range(lo, hi + 1):
            ids.append("%s%02d" % (prefix, n))
    ids.extend(PROFILES)
    if len(ids) != 106:
        fail("expected ID generation failed")
    return ids


def parse_deps(value, valid):
    value = (value or "").strip()
    if value in ("", "-", "none", "null", "[]"):
        return []
    parts = [p for p in re.split(r"[\s,;]+", value) if p]
    deps = []
    for p in parts:
        if p not in valid:
            fail("dangling dependency: %s" % p)
        deps.append(p)
    return deps


def check_cycles(graph):
    color = {}

    def visit(node):
        color[node] = 1
        for dep in graph[node]:
            if color.get(dep) == 1:
                fail("dependency cycle")
            if color.get(dep, 0) == 0:
                visit(dep)
        color[node] = 2

    for node in graph:
        if color.get(node, 0) == 0:
            visit(node)


def closure(node, graph, memo):
    if node in memo:
        return memo[node]
    seen = set()
    stack = list(graph[node])
    while stack:
        dep = stack.pop()
        if dep in seen:
            continue
        seen.add(dep)
        stack.extend(graph[dep])
    result = sorted(seen)
    memo[node] = result
    return result


def nonempty_str(value):
    return isinstance(value, str) and value != ""


def validate_record(rec, valid, now):
    if not isinstance(rec, dict):
        fail("malformed evidence record")
    required = set(RECORD_FIELDS)
    allowed = required | {"activation"}
    if set(rec) - allowed or required - set(rec):
        fail("malformed evidence record")

    for field in (
        "task", "component", "version", "core", "profile", "combination",
        "os", "arch", "policy", "permissions", "verifier", "owner",
        "reviewer", "experiment_result", "technical_conformance"
    ):
        if not nonempty_str(rec[field]):
            fail("invalid evidence field: %s" % field)

    if rec["task"] not in valid:
        fail("unknown evidence task")
    if rec["profile"] == "development":
        if rec["combination"] != "development":
            fail("invalid development profile")
        if rec["permissions"] != "none":
            fail("invalid development profile")
        if rec["technical_conformance"] not in ("pending", "blocked"):
            fail("invalid development profile")
        if "activation" in rec:
            fail("invalid development profile")
        if rec["experiment_result"].lower() in ("certification", "certified"):
            fail("invalid development profile")
    elif rec["profile"] not in PROFILES:
        fail("invalid evidence profile")
    if rec["technical_conformance"] not in CONFORMANCE:
        fail("invalid technical conformance")

    evidence = rec["evidence"]
    if not isinstance(evidence, list) or not evidence:
        fail("invalid evidence list")
    if any(not nonempty_str(item) for item in evidence):
        fail("invalid evidence list")

    exceptions = rec["exceptions"]
    if not isinstance(exceptions, list):
        fail("invalid exceptions")
    if any(not isinstance(item, str) for item in exceptions):
        fail("invalid exceptions")

    issued = rec["issued"]
    expires = rec["expires"]
    if type(issued) is not int or issued < 0:
        fail("invalid issued")
    if type(expires) is not int or expires < 0:
        fail("invalid expires")
    if issued >= expires:
        fail("invalid validity interval")

    activation = rec.get("activation")
    if activation is not None:
        if not isinstance(activation, dict):
            fail("invalid activation")
        if set(activation) != {"actor", "destination", "version"}:
            fail("invalid activation")
        for key in ("actor", "destination", "version"):
            if not nonempty_str(activation[key]):
                fail("invalid activation")
        if activation["version"] != rec["version"]:
            fail("activation version mismatch")

    out = {field: rec[field] for field in RECORD_FIELDS}
    if activation is not None:
        out["activation"] = activation

    out["stale"] = issued > now or now >= expires
    out["adverse"] = rec["experiment_result"].lower() in NEGATIVE_RESULTS
    out["revoked"] = rec["technical_conformance"] == "revoked"
    return out


def load_evidence(path, valid):
    records = {}
    if not path:
        return records
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except Exception:
        fail("cannot read evidence")
    if not isinstance(data, list):
        fail("evidence must be a JSON array")

    now = int(time.time())
    for raw in data:
        rec = validate_record(raw, valid, now)
        records.setdefault(rec["task"], []).append(rec)
    return records


def main():
    if len(sys.argv) not in (2, 3):
        fail("usage: inventory.py BACKLOG_CSV [EVIDENCE_JSON]")

    expected = expected_ids()
    valid = set(expected)

    try:
        with open(sys.argv[1], "r", encoding="utf-8", newline="") as fh:
            reader = csv.DictReader(fh)
            if reader.fieldnames != HEADER:
                fail("invalid CSV header")
            rows = {}
            for row in reader:
                if None in row or any(v is None for v in row.values()):
                    fail("malformed CSV row")
                tid = row["id"]
                if tid != tid.strip() or tid not in valid or tid in rows:
                    fail("invalid or duplicate ID")
                if not (row["responsable"] or "").strip():
                    fail("missing owner")
                if not (row["revisor"] or "").strip():
                    fail("missing reviewer")
                if row["estado"] not in STATUS:
                    fail("invalid status")
                rows[tid] = row
    except SystemExit:
        raise
    except Exception:
        fail("cannot read backlog")

    if set(rows) != valid:
        fail("backlog ID set mismatch")

    graph = {}
    for tid in expected:
        graph[tid] = parse_deps(rows[tid]["requiere"], valid)
    check_cycles(graph)

    evidence = load_evidence(sys.argv[2] if len(sys.argv) == 3 else None, valid)
    memo = {}

    profile_requirements = {
        profile: closure(profile, graph, memo) for profile in PROFILES
    }

    items = []
    for tid in expected:
        row = rows[tid]
        items.append({
            "id": tid,
            "state": IMPL[row["estado"]],
            "roles": {
                "owner": row["responsable"],
                "reviewer": row["revisor"],
            },
            "requirements": closure(tid, graph, memo),
            "records": evidence.get(tid, []),
        })

    all_records = [rec for item in items for rec in item["records"]]
    result = {
        "total": len(items),
        "expected_total": 106,
        "summary": {
            "missing_evidence": sum(1 for item in items if not item["records"]),
            "stale_evidence": sum(1 for rec in all_records if rec["stale"]),
            "negative_evidence": sum(1 for rec in all_records if rec["adverse"]),
            "revoked_evidence": sum(1 for rec in all_records if rec["revoked"]),
        },
        "profile_requirements": profile_requirements,
        "items": items,
    }
    json.dump(result, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
