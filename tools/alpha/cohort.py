#!/usr/bin/env python3
import argparse
import json
import os
import subprocess
import sys
from collections import Counter
from pathlib import Path

LEDGER_SCHEMA = "cohort-ledger/1"
REQUIRED_REVISIONS = 301
REQUIRED_CHANGES = 300

PROJECTS = (
    ("click", "pallets/click", "fb0a8e1a6283e5267478120a6cc0a01909fff3b0"),
    ("httpie", "httpie/cli", "5b604c37c6c67e18e7c3e9aee6c88a8c22b98345"),
    ("fd", "sharkdp/fd", "5affead914165b146cfc7d2e0a8a571906e6c892"),
    ("ripgrep", "BurntSushi/ripgrep", "496a9db8afade4e21334133af92fabff15f7cf4e"),
    ("jq", "jqlang/jq", "d5574cd7ce3ce9b0705c30246cdab317aa0b35e2"),
    ("github", "cli/cli", "fea3a83c6647560cbab9245ac8c3056a7c78e646"),
)

PROJECT_EXTS = {
    "click": (".py",),
    "httpie": (".py",),
    "fd": (".rs",),
    "ripgrep": (".rs",),
    "jq": (".c", ".h"),
    "github": (".go",),
}

LOCK_PAIRS = (
    ("cargo", "Cargo.toml", ("Cargo.lock",)),
    ("go", "go.mod", ("go.sum",)),
    ("poetry", "pyproject.toml", ("poetry.lock",)),
    ("uv", "pyproject.toml", ("uv.lock",)),
    ("pipenv", "Pipfile", ("Pipfile.lock",)),
)
GENERATOR_LABELS = ("cargo", "go", "poetry", "uv", "pipenv")
EXCLUDE_COMPONENTS = frozenset(("vendor", "docs", "generated"))

RECORD_MARK = b"\x1e"
FIELD_MARK = b"\x1f"
HEADER_END = b"\x1d"


def make_env():
    return {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_OPTIONAL_LOCKS": "0",
        "GIT_NO_LAZY_FETCH": "1",
        "LC_ALL": "C",
    }


GIT_ENV = make_env()


def run_git(repo, args):
    cmd = [
        "git",
        "--no-replace-objects",
        "--no-pager",
        "-c",
        "core.quotepath=false",
        "--git-dir",
        str(repo),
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


def canonical_json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def missing_row(project, index, reason):
    return {
        "schema": LEDGER_SCHEMA,
        "project": project,
        "index": index,
        "status": "missing",
        "reason": reason,
        "parent": None,
        "revision": None,
        "changed_count": 0,
        "source_count": 0,
        "test_count": 0,
        "other_count": 0,
        "source_test": None,
        "generators": [],
    }


def ok_row(
    project,
    index,
    parent,
    revision,
    changed_count,
    source_count,
    test_count,
    other_count,
    source_test,
    generators,
):
    return {
        "schema": LEDGER_SCHEMA,
        "project": project,
        "index": index,
        "status": "ok",
        "reason": None,
        "parent": parent,
        "revision": revision,
        "changed_count": changed_count,
        "source_count": source_count,
        "test_count": test_count,
        "other_count": other_count,
        "source_test": source_test,
        "generators": generators,
    }


def path_parts(path):
    return path.replace("\\", "/").split("/")


def excluded_path(parts):
    for part in parts:
        if part.lower() in EXCLUDE_COMPONENTS:
            return True
    return False


def test_path(parts):
    if any(part.lower() == "tests" for part in parts[:-1]):
        return True
    base = parts[-1].lower()
    stem, ext = os.path.splitext(base)
    if base.endswith("_test.go"):
        return True
    if ext == ".py" and base.startswith("test_"):
        return True
    if base.startswith("test."):
        return True
    if stem.endswith("_test") or stem.endswith("_tests"):
        return True
    return False


def classify_paths(paths, allowed_exts):
    source_paths = []
    test_count = 0
    for path in paths:
        parts = path_parts(path)
        if excluded_path(parts):
            continue
        base = parts[-1]
        ext = os.path.splitext(base)[1].lower()
        if ext not in allowed_exts:
            continue
        if test_path(parts):
            test_count += 1
        else:
            source_paths.append(path)
    source_count = len(source_paths)
    other_count = len(paths) - source_count - test_count
    if source_count > 0 and test_count > 0:
        label = "both"
    elif source_count > 0:
        label = "source_only"
    elif test_count > 0:
        label = "test_only"
    else:
        label = "no_code"
    return source_count, test_count, other_count, label, source_paths


def generator_cochanges(paths):
    exact = set(paths)
    labels = []
    for label, manifest_name, lock_names in LOCK_PAIRS:
        if manifest_name in exact and any(name in exact for name in lock_names):
            labels.append(label)
    return sorted(set(labels))


def parse_paths(data):
    paths = []
    for item in data.split(b"\0"):
        if not item:
            continue
        if item in (b"\n", b"\r", b"\r\n"):
            continue
        if item.startswith(b"\r\n"):
            item = item[2:]
        elif item.startswith((b"\n", b"\r")):
            item = item[1:]
        if not item:
            continue
        paths.append(item.decode("utf-8", "replace"))
    return paths


def read_log_changes(repo, revision):
    args = [
        "log",
        "--first-parent",
        "--diff-merges=first-parent",
        "--name-only",
        "-z",
        "--no-renames",
        "--no-ext-diff",
        "--no-textconv",
        "--format=%x1e%H%x1f%P%x1d",
        "--max-count=" + str(REQUIRED_REVISIONS),
        revision,
    ]
    ok, output = run_git(repo, args)
    if not ok:
        return False, []

    records = []
    for chunk in output.split(RECORD_MARK):
        if not chunk:
            continue
        header, sep, rest = chunk.partition(HEADER_END)
        if not sep:
            continue
        fields = header.split(FIELD_MARK)
        if len(fields) < 2:
            continue
        commit = fields[0].decode("utf-8", "replace").strip()
        parents = fields[1].decode("utf-8", "replace").split()
        parent = parents[0] if parents else None
        records.append((commit, parent, parse_paths(rest)))

    if not records:
        return False, []

    changes = []
    for i in range(len(records) - 1):
        child, parent, paths = records[i]
        if parent is None:
            parent = records[i + 1][0]
        changes.append((parent, child, paths))
    changes.reverse()
    return True, changes


def read_diff_tree_changes(repo, revision):
    ok, output = run_git(
        repo,
        [
            "rev-list",
            "--first-parent",
            "--max-count=" + str(REQUIRED_REVISIONS),
            revision,
        ],
    )
    if not ok:
        return False, []

    commits = [
        token.decode("utf-8", "replace")
        for token in output.split()
        if token
    ][:REQUIRED_REVISIONS]
    commits.reverse()

    changes = []
    for i in range(len(commits) - 1):
        parent = commits[i]
        child = commits[i + 1]
        ok, output = run_git(
            repo,
            [
                "diff-tree",
                "-r",
                "--no-commit-id",
                "--name-only",
                "-z",
                "--no-renames",
                "--no-ext-diff",
                "--no-textconv",
                parent,
                child,
            ],
        )
        paths = parse_paths(output) if ok else None
        changes.append((parent, child, paths))
    return True, changes


def load_changes(repo, revision):
    ok, changes = read_log_changes(repo, revision)
    if ok:
        return True, changes
    return read_diff_tree_changes(repo, revision)


def sequence_metric(indices, source_paths_by_index, complete):
    positives = len(indices)
    third_index = indices[2] if positives >= 3 else None
    distinct3 = None
    if source_paths_by_index is not None and positives >= 3:
        names = set()
        for index in indices[:3]:
            names.update(source_paths_by_index.get(index, ()))
        distinct3 = len(names)

    third_ok = positives >= 3
    if source_paths_by_index is not None:
        third_ok = third_ok and distinct3 is not None and distinct3 >= 2

    eighth_index = indices[7] if positives >= 8 else None
    valid = bool(complete and third_ok and eighth_index is not None)
    residual = positives - 8 if valid else None

    return {
        "positives": positives,
        "third_index": third_index,
        "distinct3": distinct3,
        "third_ok": third_ok,
        "eighth_index": eighth_index,
        "residual": residual,
        "valid": valid,
    }


def build_categories(ok_rows, source_proxy, complete):
    source_indices = [
        row["index"] for row in ok_rows if row["source_test"] == "both"
    ]
    categories = [
        {
            "name": "source/test",
            "distinct_claimed": True,
            "metric": sequence_metric(source_indices, source_proxy, complete),
        }
    ]
    for label in GENERATOR_LABELS:
        indices = [
            row["index"] for row in ok_rows if label in row["generators"]
        ]
        categories.append(
            {
                "name": "manifest+lock:" + label,
                "distinct_claimed": False,
                "metric": sequence_metric(indices, None, complete),
            }
        )
    return categories


def missing_project_result(project, revision, reason):
    rows = [
        missing_row(project, index, reason)
        for index in range(REQUIRED_CHANGES)
    ]
    return rows, {
        "project": project,
        "revision": revision,
        "revisions_present": 0,
        "observed_changes": 0,
        "missing_count": REQUIRED_CHANGES,
        "missing_reasons": {reason: REQUIRED_CHANGES},
        "categories": build_categories([], {}, False),
    }


def process_project(root, project, revision):
    repo = root / (project + ".git")
    if not repo.is_dir():
        return missing_project_result(project, revision, "repo_missing")

    ok, changes = load_changes(repo, revision)
    if not ok:
        return missing_project_result(project, revision, "pin_or_repo_unreadable")

    available = min(REQUIRED_CHANGES, len(changes))
    start_index = REQUIRED_CHANGES - available
    rows = [
        missing_row(project, index, "shallow_history")
        for index in range(start_index)
    ]
    source_proxy = {}
    allowed_exts = PROJECT_EXTS[project]

    for offset in range(available):
        index = start_index + offset
        parent, child, paths = changes[offset]
        if paths is None:
            rows.append(missing_row(project, index, "diff_failed"))
            continue

        source_count, test_count, other_count, label, source_paths = classify_paths(
            paths, allowed_exts
        )
        generators = generator_cochanges(paths)
        rows.append(
            ok_row(
                project,
                index,
                parent,
                child,
                len(paths),
                source_count,
                test_count,
                other_count,
                label,
                generators,
            )
        )
        if label == "both":
            source_proxy[index] = tuple(sorted(set(source_paths)))

    while len(rows) < REQUIRED_CHANGES:
        rows.append(missing_row(project, len(rows), "missing_history"))
    rows = rows[:REQUIRED_CHANGES]

    ok_rows = [row for row in rows if row["status"] == "ok"]
    missing_rows = [row for row in rows if row["status"] == "missing"]
    complete = len(missing_rows) == 0 and available == REQUIRED_CHANGES
    categories = build_categories(ok_rows, source_proxy, complete)

    return rows, {
        "project": project,
        "revision": revision,
        "revisions_present": min(REQUIRED_REVISIONS, len(changes) + 1),
        "observed_changes": len(ok_rows),
        "missing_count": len(missing_rows),
        "missing_reasons": dict(
            Counter(row["reason"] for row in missing_rows)
        ),
        "categories": categories,
    }


def display_index(value):
    return "insufficient" if value is None else str(value)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("root")
    parser.add_argument("--ledger", action="store_true")
    args = parser.parse_args()

    root = Path(args.root)
    if not root.is_dir():
        sys.stderr.write("root directory not found\n")
        return 2

    all_rows = []
    summaries = []
    for project, _, revision in PROJECTS:
        rows, summary = process_project(root, project, revision)
        all_rows.extend(rows)
        summaries.append(summary)

    if args.ledger:
        for row in all_rows:
            sys.stdout.write(canonical_json(row) + "\n")
        return 0

    out = []
    out.append("# Cohort summary")
    out.append("")
    out.append(
        "Ledger schema: `{}`. Required: {} revisions and {} changes per project. "
        "Positive revision means a first-parent change touching both source and test paths for source/test, "
        "or both manifest and lock paths for a manifest+lock category. "
        "Thresholds use distinct revision indices. Source/test requires at least two distinct changed source paths "
        "by the third positive. Manifest+lock proxies use the third and eighth positives without claiming distinct values. "
        "Residual counts positives strictly after the eighth positive. Values are optimistic upper bounds only. "
        "No synthesis is performed.".format(
            LEDGER_SCHEMA, REQUIRED_REVISIONS, REQUIRED_CHANGES
        )
    )
    out.append("")
    out.append(
        "| Project | Category | Revs | Chg | Miss | Pos | At positive 3 | Src paths by 3 | At positive 8 | Resid after 8 | Status |"
    )
    out.append(
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | --- | ---: | ---: | --- |"
    )

    for summary in summaries:
        for category in summary["categories"]:
            metric = category["metric"]
            at3 = display_index(metric["third_index"])
            at8 = display_index(metric["eighth_index"])
            if category["distinct_claimed"]:
                paths3 = (
                    "insufficient"
                    if metric["distinct3"] is None
                    else str(metric["distinct3"])
                )
            else:
                paths3 = "not claimed"
            residual = (
                str(metric["residual"])
                if metric["valid"]
                else "insufficient"
            )
            status = (
                "optimistic upper bound"
                if metric["valid"]
                else "insufficient"
            )
            out.append(
                "| {} | {} | {} | {} | {} | {} | {} | {} | {} | {} | {} |".format(
                    summary["project"],
                    category["name"],
                    summary["revisions_present"],
                    summary["observed_changes"],
                    summary["missing_count"],
                    metric["positives"],
                    at3,
                    paths3,
                    at8,
                    residual,
                    status,
                )
            )

    missing_lines = []
    for summary in summaries:
        if summary["missing_count"]:
            reasons = ", ".join(
                "{}={}".format(reason, count)
                for reason, count in sorted(summary["missing_reasons"].items())
            )
            missing_lines.append(
                "{}: {}".format(summary["project"], reasons)
            )
    if missing_lines:
        out.append("")
        out.append("Missing reasons: " + ". ".join(missing_lines) + ".")

    out.append("")
    out.append("Ledger rows: {}.".format(len(all_rows)))
    out.append("")
    out.append("Limitations:")
    limitations = [
        "Read-only local bare git only. No network, messages, file contents, or file writes.",
        "History is first-parent only and uses at most 301 revisions per project.",
        "Source/test and manifest+lock counts are path descriptors only.",
        "Distinct paths are not parameter values. Distinct dependency values are not claimed.",
        "Independence, natural negatives, intent, compatible schemas, costs, activation, and realized return are not inferred.",
        "First correction is unknown because intent is not inferred from paths.",
        "Generator availability is unknown.",
    ]
    for item in limitations:
        out.append("- " + item)

    sys.stdout.write("\n".join(out) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
