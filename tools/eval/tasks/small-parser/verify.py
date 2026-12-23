import os
import sys

ROOT = os.getcwd()
sys.path.insert(0, ROOT)
import parser

cases = [
    ("1", 1),
    ("1+2*3", 7),
    ("(1+2)*3", 9),
    ("-4 + 10", 6),
    ("2 * (3 + 4) - 5", 9),
    (" 7 ", 7),
    ("--3", 3),
    ("10 - 2 - 3", 5),
    ("2 * -3", -6),
    ("-(2+3) * -2", 10),
]
for expr, expected in cases:
    got = parser.evaluate(expr)
    if got != expected:
        sys.exit(f"evaluate({expr!r}) = {got!r}, want {expected!r}")

for expr in ["", "   ", "1 +", "(2", "2 3", "1 $ 2", "()", "*3"]:
    try:
        got = parser.evaluate(expr)
    except ValueError:
        continue
    except Exception as exc:
        sys.exit(f"evaluate({expr!r}) raised {type(exc).__name__}, want ValueError")
    sys.exit(f"evaluate({expr!r}) returned {got!r}, want ValueError")
print("ok")
