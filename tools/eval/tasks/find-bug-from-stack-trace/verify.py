import os
import subprocess
import sys

ROOT = os.getcwd()
EXPECTED_REPORT = '''from stats import summarize


def main():
    rows = [
        {"name": "a", "seconds": 3},
        {"name": "b", "seconds": 5},
        {"name": "c", "seconds": 7},
    ]
    print(summarize(rows))


if __name__ == "__main__":
    main()
'''
with open(os.path.join(ROOT, "report.py"), encoding="utf-8") as handle:
    if handle.read() != EXPECTED_REPORT:
        sys.exit("report.py was modified")

sys.path.insert(0, ROOT)
import stats

for rows, expected in [
    ([], 0),
    ([{"seconds": 3}], 3),
    ([{"seconds": 3}, {"seconds": 5}, {"seconds": 7}], 15),
    ([{"seconds": -2}, {"seconds": 4}], 2),
]:
    got = stats.summarize(rows)
    if got != expected:
        sys.exit(f"summarize({rows!r}) = {got!r}, want {expected!r}")

proc = subprocess.run([sys.executable, "report.py"], cwd=ROOT, capture_output=True, text=True)
if proc.returncode != 0 or proc.stdout.strip() != "15":
    sys.exit("report.py did not print 15:\n" + proc.stdout + proc.stderr)
print("ok")
