"""Replay the two local development registries through the audited product base."""
import io
import json
import re
import subprocess


BASE = "bfb6daa534b2dd88b8367db5b3311a541aa86d83"


def snapshots(path):
    git = ["git", "--no-replace-objects"]
    revisions = subprocess.check_output([
        *git, "log", "--first-parent", "--reverse", "--format=%H", BASE, "--", path
    ], text=True).splitlines()
    queries = "".join(f"{rev}:{path}\n" for rev in revisions)
    blobs = io.BytesIO(subprocess.check_output([*git, "cat-file", "--batch"], input=queries.encode()))
    for rev in revisions:
        _, kind, size = blobs.readline().split()
        if kind != b"blob":
            raise ValueError(f"Missing {path} at {rev}")
        source = blobs.read(int(size)).decode()
        if blobs.read(1) != b"\n":
            raise ValueError(f"Truncated {path} at {rev}")
        yield rev[:7], source


def names(text, key):
    table = re.search(rf"const {key}: \[str; (\d+)\] = \[(.*?)\]", text, re.S)
    if not table:
        return set()
    entries = set(re.findall(r'"/?([a-z]+)"', table[2]))
    if len(entries) != int(table[1]):
        raise ValueError(f"Unsupported {key} syntax or duplicate entry")
    return entries


def commands():
    rows = []
    previous = set()
    for rev, source in snapshots("src/commands.blood"):
        menu = names(source, "CMD_NAMES")
        parser = names(source, "PARSE_NAMES")
        if parser and menu != parser:
            raise ValueError(f"Parser and menu disagree at {rev}")
        rows.append([rev, int(bool(parser)), " ".join(sorted(menu - previous))])
        previous = menu
    return rows


def cases():
    rows, negatives = [], []
    guarded = None
    previous = None
    additions = 0
    for rev, source in snapshots("tools/ci/smoke.c"):
        code, marker, rest = source.partition("} CASES[] = {")
        if not marker:
            if previous is not None:
                raise ValueError(f"Missing CASES at {rev}")
            continue
        registry = rest.partition("};")[0]
        if "#ifdef __APPLE__" in registry and guarded is None:
            guarded = rev
        functions = set(re.findall(r"^static void (\w+)\(void\) \{", code, re.M))
        pairs = {(fn, label) for label, fn in re.findall(r'\{"([^"]+)", (\w+)\}', registry)}
        if previous is not None:
            fresh = functions - previous[0]
            guesses = {fn: fn.replace("_", "-") for fn in fresh}
            observed = pairs - previous[1]
            unregistered = fresh - {fn for fn, _ in observed}
            if unregistered:
                negatives.append([rev, sorted(unregistered)])
            if observed:
                additions += 1
                group = "warm" if additions <= 8 else "later"
                for fn, label in sorted(observed):
                    guess = guesses.get(fn)
                    rows.append([rev, group, fn, guess, label, int(guess == label)])
        previous = functions, pairs
    return rows, negatives, guarded


def summarize(revisions):
    unique = list(dict.fromkeys(revisions))
    return dict(positive_revisions=len(unique), third=unique[2] if len(unique) >= 3 else None,
                eighth=unique[7] if len(unique) >= 8 else None, after_eighth=len(unique[8:]))


def main():
    menu = commands()
    rows, negatives, guarded = cases()
    later = [row for row in rows if row[1] == "later"]
    failures = [row for row in later if not row[-1]]
    split = next(i for i, row in enumerate(rows) if row[0] == guarded)
    last_split = max(i for i, (_, parser, _) in enumerate(menu) if parser)
    summary = {
        "split_commands": summarize(rev for rev, parser, added in menu if parser and added),
        "shared_commands": summarize(rev for rev, _, added in menu[last_split + 1:] if added),
        "all_case_pairs": summarize(row[0] for row in rows),
        "cases_before_guard": summarize(row[0] for row in rows[:split]),
        "cases_from_guard": summarize(row[0] for row in rows[split:]),
        "later_pairs": len(later),
        "later_matching_pairs": len(later) - len(failures),
        "later_matching_revisions": len({row[0] for row in later} - {row[0] for row in failures}),
    }
    print(json.dumps(dict(base=BASE, summary=summary, commands=menu, cases=rows,
                          first_platform_guard=guarded, unregistered=negatives), indent=2))


if __name__ == "__main__":
    main()
