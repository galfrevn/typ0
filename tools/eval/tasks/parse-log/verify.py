import json
import os
import subprocess
import sys
import tempfile

ROOT = os.getcwd()
SAMPLE = "\n".join([
    "2026-01-15T12:00:01Z INFO GET /api/users 200 12ms",
    "2026-01-15T12:00:02Z WARN POST /api/orders 201 30ms",
    "2026-01-15T12:00:03Z ERROR GET /api/missing 404 5ms",
    "malformed line here",
    "2026-01-15T12:00:04Z ERROR POST /api/orders 500 100ms",
    "2026-01-15T12:00:05Z INFO GET /api/users 200 8ms",
    "",
]) + "\n"
EXPECTED = {
    "levels": {"INFO": 2, "WARN": 1, "ERROR": 2},
    "statuses": {"200": 2, "201": 1, "404": 1, "500": 1},
    "total_ms": 155,
    "error_paths": ["/api/missing", "/api/orders"],
}

sys.path.insert(0, ROOT)
import parse_log

got = parse_log.summarize(SAMPLE)
if got != EXPECTED:
    sys.exit(f"summarize returned {got!r}, want {EXPECTED!r}")

handle = tempfile.NamedTemporaryFile("w", suffix=".log", delete=False, dir=ROOT)
try:
    handle.write(SAMPLE)
    handle.close()
    proc = subprocess.run(
        [sys.executable, "parse_log.py", handle.name],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        sys.exit("CLI failed:\n" + proc.stdout + proc.stderr)
    text = proc.stdout.strip()
    if text != json.dumps(EXPECTED, sort_keys=True):
        sys.exit(f"CLI printed {text!r}")
finally:
    try:
        os.unlink(handle.name)
    except OSError:
        pass
print("ok")
