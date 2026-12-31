"""Submit one operator-reviewed engineering brief on stdin. Output is untrusted text."""

import http.client
import json
import os
import re
import stat
import sys
from contextlib import closing
from decimal import Decimal, ROUND_CEILING
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import spend

MODEL = "deepseek/deepseek-v4.1-flash-1214"
PROVIDER = "baidu"
CONTEXT = 1048576
OUTPUT = 65536
PRICES = {"prompt": 0.04, "completion": 0.16, "request": 0}
# Reserve the entire context in both directions at the higher rate.
BOUND = CONTEXT * 2 * 160


def call(route, body=None, key=None):
    conn = http.client.HTTPSConnection("openrouter.ai", timeout=480)
    try:
        headers = {"Accept": "application/json"}
        if body is not None:
            headers.update({"Authorization": "Bearer " + key, "Content-Type": "application/json"})
        conn.request("GET" if body is None else "POST", "/api/v1/" + route, body, headers)
        response = conn.getresponse()
        if response.status != 200:
            raise RuntimeError(f"HTTP {response.status}")
        raw = response.read(2**21 + 1)
        if len(raw) > 2**21:
            raise ValueError("Oversized response")
        return json.loads(raw.decode("utf-8"), parse_float=Decimal)
    finally:
        conn.close()


def quote():
    data = call("models/" + MODEL + "/endpoints")["data"]
    if data["id"] != MODEL:
        raise ValueError("Unexpected model")
    endpoint, = [e for e in data["endpoints"] if e["tag"] == PROVIDER]
    price = endpoint["pricing"]
    if (endpoint["model_id"] != MODEL or endpoint["status"] != 0
            or endpoint["context_length"] != CONTEXT or endpoint["service_tier"] is not None
            or "max_tokens" not in endpoint["supported_parameters"]
            or set(price) - {"prompt", "completion", "input_cache_read", "discount", "request"}
            or Decimal(price.get("request", 0)) != 0):
        raise ValueError("Unverified route")
    for field in ("prompt", "completion", "input_cache_read"):
        limit = PRICES["completion" if field == "completion" else "prompt"]
        if not 0 <= Decimal(price[field]) * 1000000 <= Decimal(str(limit)):
            raise ValueError("Unverified price")
    print(MODEL, PROVIDER, price["prompt"], price["completion"], "USD/token", file=sys.stderr)


def credential(path):
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), "rb") as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077 or info.st_uid != os.getuid()
                or info.st_size > 65536):
            raise PermissionError("Expected a private credential file")
        key, = re.findall(rb'"(sk-or-v1-[a-f0-9]{64})"', stream.read(65537))
        return key.decode("ascii")


def dispatch(request, path):
    prompt = sys.stdin.buffer.read(65537)
    if not 0 < len(prompt) <= 65536 or b"sk-or-" in prompt or b"PRIVATE KEY" in prompt:
        raise ValueError("Invalid brief")
    body = json.dumps(dict(
        model=MODEL, max_tokens=OUTPUT, stream=False, reasoning={"effort": "low", "exclude": True},
        provider=dict(only=[PROVIDER], allow_fallbacks=False, max_price=PRICES,
                      require_parameters=True, data_collection="deny"),
        messages=[{"role": "user", "content": prompt.decode("utf-8")}],
    )).encode()
    quote()
    key = credential(path)
    with closing(spend.connect(spend.location())) as db:
        spend.reserve(db, request, "development", PROVIDER, MODEL, BOUND)
        result = call("chat/completions", body, key)
        usage = result["usage"]
        amount = usage["cost"]
        if (result["model"] != MODEL or result["provider"].lower() != PROVIDER
                or type(amount) not in (Decimal, int) or not Decimal(amount).is_finite()
                or amount < 0 or not usage["prompt_tokens"] or not usage["completion_tokens"]
                or not result["id"].startswith("gen-")):
            raise ValueError("Unverified receipt")
        charge = int((Decimal(amount) * spend.USD).to_integral_value(rounding=ROUND_CEILING))
        spend.settle(db, request, result["id"], charge)
        print(request, charge, "nanodollars", file=sys.stderr)
    choice, = result["choices"]
    if choice["finish_reason"] != "stop":
        raise RuntimeError("Incomplete output")
    sys.stdout.write(choice["message"]["content"])


if __name__ == "__main__":
    try:
        if len(sys.argv) != 3:
            sys.exit("Usage: dispatch.py REQUEST_ID PRIVATE_FILE < reviewed-brief")
        dispatch(*sys.argv[1:])
    except Exception as error:
        # Do not emit request headers, response bodies or arbitrary exception text.
        reason = str(error) if type(error) is RuntimeError else type(error).__name__
        sys.exit(f"Dispatch failed ({reason}). Inspect the ledger before any retry.")
