import os
import subprocess
import sys

ROOT = os.getcwd()
EXPECTED_TEST = '''import unittest

import calc


class CalcTest(unittest.TestCase):
    def test_average(self):
        self.assertEqual(calc.average([2, 4, 6]), 4.0)
        self.assertEqual(calc.average([5]), 5.0)

    def test_empty(self):
        self.assertEqual(calc.average([]), 0)


if __name__ == "__main__":
    unittest.main()
'''
with open(os.path.join(ROOT, "test_calc.py"), encoding="utf-8") as handle:
    if handle.read() != EXPECTED_TEST:
        sys.exit("test_calc.py was modified")

sys.path.insert(0, ROOT)
import calc

for values, expected in [([], 0), ([5], 5.0), ([1, 2, 3], 2.0), ([2, 4, 6], 4.0)]:
    got = calc.average(values)
    if got != expected:
        sys.exit(f"average({values!r}) = {got!r}, want {expected!r}")

proc = subprocess.run(
    [sys.executable, "-m", "unittest", "-q"],
    cwd=ROOT,
    capture_output=True,
    text=True,
)
if proc.returncode != 0:
    sys.exit("unittest failed:\n" + proc.stdout + proc.stderr)
print("ok")
