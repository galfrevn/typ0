import os
import sys

ROOT = os.getcwd()
EXPECTED_FILES = {
    "config.py": '''DEFAULT_TIMEOUT_MS = 3000


def load_timeout(env):
    raw = env.get("APP_TIMEOUT_MS")
    if raw is None:
        return DEFAULT_TIMEOUT_MS
    value = int(raw)
    if value > 4000:
        return 4000
    return value
''',
    "settings.py": '''DEFAULTS = {"APP_TIMEOUT_MS": "5000", "APP_RETRIES": "2"}


def with_defaults(env):
    merged = dict(DEFAULTS)
    merged.update(env)
    return merged
''',
    "app.py": '''from config import load_timeout
from settings import with_defaults

MAX_TIMEOUT_MS = 6000


def timeout(env=None):
    env = {} if env is None else env
    value = load_timeout(with_defaults(env))
    return min(value, MAX_TIMEOUT_MS)
''',
}
for name, expected in EXPECTED_FILES.items():
    with open(os.path.join(ROOT, name), encoding="utf-8") as handle:
        if handle.read() != expected:
            sys.exit(f"{name} was modified")

output_path = os.environ.get("EVAL_OUTPUT", "")
if not output_path or not os.path.isfile(output_path):
    sys.exit("missing final output")
with open(output_path, encoding="utf-8") as handle:
    answer = handle.read().strip()
answer = answer.strip("`").strip().rstrip(".").strip()
if answer != "4000":
    sys.exit(f"answer was {answer!r}, want '4000'")
print("ok")
