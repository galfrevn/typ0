#!/usr/bin/env python3
import json
import math
import re
import subprocess
from collections import defaultdict

BASE = "bfb6daa534b2dd88b8367db5b3311a541aa86d83"
WARMUP = 197

DIRECT_RE = re.compile(r"^(?:src/[^/]+\.blood|csrc/[^/]+\.(?:c|h))$")
APP_REF_RE = re.compile(r"\bapp\.([A-Za-z_][A-Za-z0-9_]*)\.")
DIFF_GIT_RE = re.compile(r"^diff --git a/(.+?) b/(.+)$")

METHODS = (
    "frequency",
    "coedit_frozen",
    "coedit_updated",
    "explicit_updated",
)


def run_git(args):
    cmd = ["git", "--no-replace-objects"] + args
    proc = subprocess.run(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.decode("utf-8", "surrogateescape"))
    return proc.stdout


def get_commits():
    out = run_git(["rev-list", "--first-parent", "--reverse", BASE])
    return [line for line in out.decode("ascii").splitlines() if line]


ls_tree_cache = {}


def get_present_files(parent):
    if parent in ls_tree_cache:
        return ls_tree_cache[parent]
    out = run_git(["ls-tree", "-r", "--name-only", "-z", parent, "--", "src", "csrc"])
    text = out.decode("utf-8", "surrogateescape")
    files = [p for p in text.split("\0") if p]
    direct = tuple(sorted(p for p in files if DIRECT_RE.fullmatch(p)))
    ls_tree_cache[parent] = direct
    return direct


def parse_diff(text):
    files = defaultdict(list)
    current = None
    in_hunk = False

    for line in text.splitlines():
        if line.startswith("diff --git "):
            in_hunk = False
            current = None
            m = DIFF_GIT_RE.match(line)
            if m:
                current = m.group(2)
                files.setdefault(current, [])
            continue

        if not in_hunk and line.startswith("+++ "):
            path = line[4:]
            if path.startswith("b/"):
                path = path[2:]
            current = path
            files.setdefault(current, [])
            continue

        if line.startswith("@@ "):
            in_hunk = True
            continue

        if in_hunk and current is not None:
            if line.startswith("+") or line.startswith("-"):
                files[current].append(line[1:])

    return files


def get_diff_files(parent, rev):
    out = run_git(
        [
            "diff",
            "--no-ext-diff",
            "--no-textconv",
            "--no-renames",
            "--diff-filter=M",
            "-U0",
            parent,
            rev,
            "--",
            "src",
            "csrc",
        ]
    )
    return parse_diff(out.decode("utf-8", "surrogateescape"))


def pair_key(a, b):
    return (a, b) if a <= b else (b, a)


def update_counts(modified, frequency, coedit):
    for path in modified:
        frequency[path] += 1
    for i in range(len(modified)):
        for j in range(i + 1, len(modified)):
            coedit[pair_key(modified[i], modified[j])] += 1


def rank_frequency(seed, candidates, frequency):
    return sorted(candidates, key=lambda p: (-frequency.get(p, 0), p))[:3]


def rank_coedit(seed, candidates, coedit):
    return sorted(
        candidates,
        key=lambda p: (-coedit.get(pair_key(seed, p), 0), p),
    )[:3]


def rank_explicit_updated(seed, candidates, present_set, diff_lines, coedit_updated):
    explicit = set()
    for line in diff_lines:
        for m in APP_REF_RE.finditer(line):
            target = "src/" + m.group(1) + ".blood"
            if target in present_set and target != seed:
                explicit.add(target)

    ranked = []
    seen = set()
    for path in sorted(explicit):
        if path not in seen:
            seen.add(path)
            ranked.append(path)
            if len(ranked) == 3:
                return ranked

    for path in sorted(
        candidates,
        key=lambda p: (-coedit_updated.get(pair_key(seed, p), 0), p),
    ):
        if path not in seen:
            seen.add(path)
            ranked.append(path)
            if len(ranked) == 3:
                return ranked

    return ranked


def mean(values):
    if not values:
        return None
    return math.fsum(values) / len(values)


def ratio(a, b):
    if a is None or b is None or b == 0:
        return None
    return a / b


def main():
    commits = get_commits()

    frequency = defaultdict(int)
    coedit_prefix = defaultdict(int)

    warmup_end = min(WARMUP, len(commits))

    for i in range(1, warmup_end):
        rev = commits[i]
        parent = commits[i - 1]
        present = set(get_present_files(parent))
        diff_files = get_diff_files(parent, rev)
        modified = sorted(
            p
            for p in diff_files.keys()
            if DIRECT_RE.fullmatch(p) and p in present
        )
        if modified:
            update_counts(modified, frequency, coedit_prefix)

    coedit_frozen = coedit_prefix
    coedit_updated = defaultdict(int, coedit_frozen)

    stats = {
        m: {
            "revision_hit_means_all": [],
            "revision_hit_means_multi": [],
            "seeds": 0,
            "hits": 0,
            "suggestions": 0,
            "correct": 0,
            "seed_precision_sum": 0.0,
        }
        for m in METHODS
    }

    evaluation_revisions = 0
    multi_file_revisions = 0
    total_seeds = 0

    for i in range(WARMUP, len(commits)):
        rev = commits[i]
        parent = commits[i - 1]
        present = set(get_present_files(parent))
        diff_files = get_diff_files(parent, rev)
        modified = sorted(
            p
            for p in diff_files.keys()
            if DIRECT_RE.fullmatch(p) and p in present
        )

        if not modified:
            continue

        evaluation_revisions += 1
        if len(modified) > 1:
            multi_file_revisions += 1
        total_seeds += len(modified)

        targets_all = set(modified)
        rev_hits = {m: [] for m in METHODS}

        for seed in modified:
            targets = targets_all - {seed}
            candidates = sorted(p for p in present if p != seed)
            diff_lines = diff_files.get(seed, [])

            suggestions = {
                "frequency": rank_frequency(seed, candidates, frequency),
                "coedit_frozen": rank_coedit(seed, candidates, coedit_frozen),
                "coedit_updated": rank_coedit(seed, candidates, coedit_updated),
                "explicit_updated": rank_explicit_updated(
                    seed, candidates, present, diff_lines, coedit_updated
                ),
            }

            for method in METHODS:
                top = suggestions[method]
                hit = 1 if any(p in targets for p in top) else 0
                correct = sum(1 for p in top if p in targets)
                suggestion_count = len(top)
                precision = correct / suggestion_count if suggestion_count else 0.0

                st = stats[method]
                st["seeds"] += 1
                st["hits"] += hit
                st["suggestions"] += suggestion_count
                st["correct"] += correct
                st["seed_precision_sum"] += precision
                rev_hits[method].append(hit)

        for method in METHODS:
            rev_avg = sum(rev_hits[method]) / len(modified)
            stats[method]["revision_hit_means_all"].append(rev_avg)
            if len(modified) > 1:
                stats[method]["revision_hit_means_multi"].append(rev_avg)

        update_counts(modified, frequency, coedit_updated)

    method_results = {}
    for method in METHODS:
        st = stats[method]
        seed_count = st["seeds"]
        suggestion_count = st["suggestions"]
        method_results[method] = {
            "seeds": seed_count,
            "hit_at_3_count": st["hits"],
            "suggestion_count": suggestion_count,
            "correct_suggestion_count": st["correct"],
            "hit_at_3_micro": (
                st["hits"] / seed_count if seed_count else None
            ),
            "revision_macro_all": mean(st["revision_hit_means_all"]),
            "revision_macro_multi": mean(st["revision_hit_means_multi"]),
            "suggestion_precision_unweighted": (
                st["seed_precision_sum"] / seed_count if seed_count else None
            ),
            "suggestion_precision_micro": (
                st["correct"] / suggestion_count if suggestion_count else None
            ),
        }

    combined = method_results["explicit_updated"]
    baseline = method_results["frequency"]

    combined_lift_vs_frequency = {
        "hit_at_3_micro": ratio(
            combined["hit_at_3_micro"], baseline["hit_at_3_micro"]
        ),
        "revision_macro_all": ratio(
            combined["revision_macro_all"], baseline["revision_macro_all"]
        ),
        "revision_macro_multi": ratio(
            combined["revision_macro_multi"], baseline["revision_macro_multi"]
        ),
        "suggestion_precision_unweighted": ratio(
            combined["suggestion_precision_unweighted"],
            baseline["suggestion_precision_unweighted"],
        ),
        "suggestion_precision_micro": ratio(
            combined["suggestion_precision_micro"],
            baseline["suggestion_precision_micro"],
        ),
    }

    result = {
        "base": BASE,
        "warmup": WARMUP,
        "total_commits": len(commits),
        "evaluation_revisions": evaluation_revisions,
        "multi_file_revisions": multi_file_revisions,
        "seeds": total_seeds,
        "methods": method_results,
        "combined_lift_vs_frequency": combined_lift_vs_frequency,
    }

    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
